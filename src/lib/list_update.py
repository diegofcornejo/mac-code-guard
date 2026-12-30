"""Las listas de dominios que se actualizan desde el repositorio: se preparan sin permisos y se aplican como root.

`prepare` baja de GitHub el manifiesto y las listas que cambiaron, los valida y los deja en una carpeta temporal de la
persona: `lists/<nombre>` y `lists.json`, que dice el commit de origen y las listas elegidas. No pide contraseña y no
toca nada instalado. Si no hay cambios no deja carpeta: el resultado tiene stage vacío y el mensaje «No hay listas nuevas.».

`apply` corre como root, desde apply-lists.zsh. Copia la lista preparada a una carpeta suya, vuelve a validar todo contra
lists_store, y recién entonces cambia `etc/lists/` y `etc/lists.json` de una vez. Lo que no es una de las cinco listas,
lo que no valida, lo que falta o un enlace hacen que no cambie nada. Tampoco ejecuta ni interpreta lo que hay en las
listas: las lee como datos.

`etc/lists.json` dice, por lista aplicada, cuándo se aplicó en esta Mac (`date`, ISO local), de qué commit salió
(`commit`) y su huella (`sha256`), con la cantidad de entradas y la versión de la fuente si la tiene. `updated` es la
hora del último cambio. Si ese archivo está dañado o no se entiende, las entradas se rearman con las listas que hay en
`etc/lists`: así la persona no queda sin poder aplicar una lista nueva.

Uso: list_update.py prepare [NOMBRE…]    imprime una línea JSON con ok, stage, changed y message
     list_update.py apply STAGE ROOT     sale con 0 si aplicó, 1 si rechazó lo preparado, 2 si el uso está mal y 3 si
                                         no se pudo guardar. El mensaje sale en una línea.
"""
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)  # con -I, Python no busca en la carpeta del programa

import lists_store  # noqa: E402
from download import NotFound, TooBig, download  # noqa: E402

REPO = "diegofcornejo/mac-code-guard"
BRANCH = "main"
COMMIT_URL = f"https://api.github.com/repos/{REPO}/commits/{BRANCH}"
RAW_URL = f"https://raw.githubusercontent.com/{REPO}"
DATA_PATH = "src/repos/data"
TIMEOUT = 20  # segundos por descarga
MAX_MANIFEST = 256 * 1024  # bytes del manifiesto o de la respuesta del commit
MAX_STAGE_MANIFEST = 256 * 1024
MAX_APPLIED = 256 * 1024  # bytes de etc/lists.json
LOCK_SECONDS = 10
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
USAGE = "Uso: list_update.py prepare [NOMBRE…] | list_update.py apply STAGE ROOT\n"
USAGE_APPLY = "Uso: list_update.py apply STAGE ROOT. STAGE es la carpeta que preparó list_update.py prepare.\n"


class _Refused(Exception):
    """Lo preparado o lo instalado no sirve: no se cambió nada."""


class _Unsaved(Exception):
    """No se pudo guardar: todo quedó como estaba."""


def _quoted(text: object) -> str:
    """Un dato que se rechazó, corto y en una línea."""
    value = text if isinstance(text, str) else repr(text)
    safe = "".join(letter if letter.isprintable() else "?" for letter in value[:60])
    return f"«{safe}{'…' if len(value) > 60 else ''}»"


def _reason(error: OSError) -> str:
    return error.strerror or type(error).__name__


def _network_reason(error: Exception) -> str:
    """Por qué no contestó la red, en palabras para la persona y sin nombres de excepciones."""
    if isinstance(error, TimeoutError):
        return "la conexión tardó demasiado"
    if isinstance(error, NotFound):
        return "GitHub no tiene lo que se pidió"
    if isinstance(error, TooBig):
        return "la respuesta es más grande de lo que se acepta"
    if isinstance(error, OSError):
        return "no hay conexión"
    return "la conexión no contestó como se esperaba"


def _defaults() -> Tuple[str, str]:
    """Los archivos de fábrica y las listas actualizadas, a partir de donde está este programa."""
    root = os.path.dirname(HERE)  # en lo instalado, la carpeta de MacCodeGuard
    return os.path.join(root, "repos", "data"), os.path.join(root, "etc", "lists")


# --- Qué listas se piden ---


def _chosen(names: Optional[Sequence[str]]) -> List[str]:
    if names is None:
        return list(lists_store.LISTS)
    chosen: List[str] = []
    for name in names:
        if not isinstance(name, str) or name not in lists_store.LISTS:
            raise ValueError(f"{_quoted(name)} no es una de las cinco listas.")
        if name not in chosen:
            chosen.append(name)
    if not chosen:
        raise ValueError("Falta decir qué lista actualizar.")
    return chosen


def _commit_of(raw: bytes) -> str:
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError("GitHub no contestó de qué commit salen las listas.") from error
    sha = document.get("sha") if isinstance(document, dict) else None
    if not isinstance(sha, str) or not COMMIT.fullmatch(sha):
        raise ValueError("GitHub no dijo de qué commit salen las listas.")
    return sha


def _manifest_of(raw: bytes) -> Dict[str, Any]:
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError("El manifiesto de listas del repositorio no se entiende.") from error
    problem = lists_store.manifest_errors(document)
    if problem:
        raise ValueError(problem)
    return document


def _installed(name: str, data_dir: str, overlay: str) -> Tuple[Optional[str], int]:
    """La huella y las entradas de la lista que vale hoy, o None y 0 si falta o no se puede usar."""
    try:
        raw = lists_store.read(name, data_dir, overlay)
    except FileNotFoundError:
        return None, 0
    except (lists_store.Invalid, OSError):
        return None, 0
    sha = hashlib.sha256(raw).hexdigest()
    try:
        count = int(lists_store.validate(name, raw)["count"])
    except lists_store.Invalid:
        count = 0
    return sha, count


def _write_new(path: str, data: bytes, mode: int) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(descriptor, view):]
    finally:
        os.close(descriptor)


def _failed(message: str) -> Dict[str, object]:
    return {"ok": False, "stage": "", "changed": {}, "message": message}


# --- Preparar ---


def prepare(names: Optional[Sequence[str]] = None, *, data_dir: Optional[str] = None, overlay: Optional[str] = None,
            parent: Optional[str] = None) -> Dict[str, object]:
    """Baja, valida y guarda en una carpeta temporal las listas elegidas que cambiaron. Ver el uso en el módulo."""
    try:
        chosen = _chosen(names)
    except ValueError as error:
        return _failed(str(error))
    default_data, default_overlay = _defaults()
    data_dir = data_dir if data_dir is not None else default_data
    overlay = overlay if overlay is not None else default_overlay
    try:
        commit = _commit_of(download(COMMIT_URL, None, TIMEOUT, MAX_MANIFEST, accept="application/vnd.github+json",
                                     same_server=True))
        manifest = _manifest_of(download(f"{RAW_URL}/{commit}/{DATA_PATH}/lists.json", None, TIMEOUT, MAX_MANIFEST,
                                         same_server=True))
    except ValueError as error:
        return _failed(str(error))
    except Exception as error:  # noqa: BLE001  (red, tiempo o un servidor que no contesta como debe)
        return _failed(f"No se pudieron consultar las listas nuevas: {_network_reason(error)}. "
                       "Revisa la conexión e inténtalo otra vez.")

    changed: Dict[str, Dict[str, int]] = {}
    needed: List[str] = []
    for name in chosen:
        entry = manifest["lists"][name]
        sha, count = _installed(name, data_dir, overlay)
        if sha == entry["sha256"]:
            continue
        needed.append(name)
        changed[name] = {"before": count, "after": int(entry["count"])}
    if not needed:
        return {"ok": True, "stage": "", "changed": {}, "message": "No hay listas nuevas."}

    files: Dict[str, bytes] = {}
    try:
        for name in needed:
            entry = manifest["lists"][name]
            raw = download(f"{RAW_URL}/{commit}/{DATA_PATH}/{name}", None, TIMEOUT, lists_store.MAX_BYTES,
                           same_server=True)
            try:
                info = lists_store.validate(name, raw)
            except lists_store.Invalid as error:
                raise ValueError(str(error)) from error
            if info["sha256"] != entry["sha256"] or info["count"] != entry["count"]:
                raise ValueError(f"{name} no coincide con lo que dice el manifiesto de listas.")
            files[name] = raw
    except ValueError as error:
        return _failed(str(error))
    except Exception as error:  # noqa: BLE001
        return _failed(f"No se pudo bajar una lista: {_network_reason(error)}. "
                       "Revisa la conexión e inténtalo otra vez.")

    stage = ""
    try:
        stage = tempfile.mkdtemp(prefix="mac-code-guard-listas.", dir=parent)
        lists_dir = os.path.join(stage, "lists")
        os.mkdir(lists_dir, 0o700)
        for name in needed:
            _write_new(os.path.join(lists_dir, name), files[name], 0o600)
        document = {"version": 1, "commit": commit, "selected": needed, "lists": manifest["lists"]}
        raw = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        _write_new(os.path.join(stage, "lists.json"), raw, 0o600)
    except OSError as error:
        if stage:
            with contextlib.suppress(OSError):
                import shutil  # noqa: PLC0415
                shutil.rmtree(stage)
        return _failed(f"No se pudo guardar la carpeta preparada ({_reason(error)}).")
    return {"ok": True, "stage": stage, "changed": changed,
            "message": f"Hay listas nuevas: {', '.join(needed)}."}


# --- Archivos, sin seguir enlaces ---


def _kind(folder_fd: int, name: str) -> Optional[str]:
    try:
        info = os.lstat(name, dir_fd=folder_fd)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode):
        return "link"
    if stat.S_ISDIR(info.st_mode):
        return "dir"
    if stat.S_ISREG(info.st_mode):
        return "file"
    return "other"


def _read_regular(folder_fd: int, name: str, limit: int) -> Optional[Tuple[bytes, os.stat_result]]:
    """Los bytes y el stat de un archivo normal, sin seguir enlaces. None si no está."""
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder_fd)
    except FileNotFoundError:
        return None
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise _Refused(f"{_quoted(name)} es un enlace a otro lugar.") from error
        raise
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise _Refused(f"{_quoted(name)} no es un archivo normal.")
        pieces = []
        left = limit + 1
        while left > 0:
            piece = os.read(descriptor, min(left, 1 << 16))
            if not piece:
                break
            pieces.append(piece)
            left -= len(piece)
    finally:
        os.close(descriptor)
    data = b"".join(pieces)
    if len(data) > limit:
        raise _Refused(f"{_quoted(name)} pasa de {limit} bytes.")
    return data, info


def _remove_tree(parent_fd: int, name: str) -> None:
    """Borra esa carpeta y lo que tiene, sin seguir enlaces."""
    try:
        folder = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    except FileNotFoundError:
        return
    try:
        for child in os.listdir(folder):
            info = os.lstat(child, dir_fd=folder)
            if stat.S_ISDIR(info.st_mode):
                _remove_tree(folder, child)
            else:
                os.unlink(child, dir_fd=folder)
    finally:
        os.close(folder)
    os.rmdir(name, dir_fd=parent_fd)


def _write_all(folder_fd: int, name: str, data: bytes, mode: int, exclusive: bool = True) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | (os.O_EXCL if exclusive else os.O_TRUNC)
    descriptor = os.open(name, flags, mode, dir_fd=folder_fd)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(descriptor, view):]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


# --- Aplicar ---


def _read_stage(stage: str) -> Tuple[str, List[str], Dict[str, Dict[str, object]], Dict[str, Tuple[bytes, Dict[str, object], Dict[str, object]]]]:
    """Lee y valida todo lo preparado, sin tocar la raíz. Devuelve commit, elegidas, manifiesto y archivos validados."""
    try:
        stage_fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as error:
        reason = "es un enlace o no es una carpeta" if error.errno in (errno.ELOOP, errno.ENOTDIR) else _reason(error)
        raise _Refused(f"La carpeta de listas preparada no se puede abrir ({reason}).") from error
    try:
        entries = set(os.listdir(stage_fd))
        if entries != {"lists", "lists.json"}:
            extra = sorted(entries - {"lists", "lists.json"})
            missing = sorted({"lists", "lists.json"} - entries)
            detail = f"sobra {_quoted(extra[0])}" if extra else f"falta {missing[0]}"
            raise _Refused(f"La carpeta de listas preparada no sirve: {detail}.")
        found = _read_regular(stage_fd, "lists.json", MAX_STAGE_MANIFEST)
        if found is None:
            raise _Refused("La carpeta de listas preparada no trae lists.json.")
        manifest, _ = found
        try:
            document = json.loads(manifest.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise _Refused("El manifiesto de listas preparado no se entiende.") from error
        problem = lists_store.manifest_errors(document)
        if problem:
            raise _Refused(problem)
        commit = document.get("commit")
        if not isinstance(commit, str) or not COMMIT.fullmatch(commit):
            raise _Refused("Las listas preparadas no dicen de qué commit salen.")
        selected = document.get("selected")
        if not isinstance(selected, list) or not selected:
            raise _Refused("Las listas preparadas no dicen cuáles actualizar.")
        chosen: List[str] = []
        for name in selected:
            if not isinstance(name, str) or name not in lists_store.LISTS:
                raise _Refused(f"{_quoted(name)} no es una de las cinco listas.")
            if name in chosen:
                raise _Refused(f"{_quoted(name)} está repetida entre las listas preparadas.")
            chosen.append(name)
        kind = _kind(stage_fd, "lists")
        if kind != "dir":
            raise _Refused("La carpeta de listas preparada no trae una carpeta lists.")
        lists_fd = os.open("lists", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=stage_fd)
        try:
            present = set(os.listdir(lists_fd))
            extra = sorted(present - set(chosen))
            if extra:
                raise _Refused(f"La carpeta de listas preparada trae {_quoted(extra[0])}, que no corresponde.")
            for name in chosen:
                if name not in present:
                    raise _Refused(f"Falta {name} en las listas preparadas.")
            files: Dict[str, Tuple[bytes, Dict[str, object], Dict[str, object]]] = {}
            for name in chosen:
                found = _read_regular(lists_fd, name, lists_store.MAX_BYTES)
                if found is None:
                    raise _Refused(f"Falta {name} en las listas preparadas.")
                raw, _ = found
                try:
                    info = lists_store.validate(name, raw)
                except lists_store.Invalid as error:
                    raise _Refused(str(error)) from error
                entry = document["lists"][name]
                if info["sha256"] != entry["sha256"] or info["count"] != entry["count"]:
                    raise _Refused(f"{name} no coincide con lo que dice el manifiesto preparado.")
                files[name] = (raw, info, entry)
            return commit, chosen, document, files
        finally:
            os.close(lists_fd)
    finally:
        os.close(stage_fd)


def _load_applied(raw: bytes) -> Dict[str, Dict[str, object]]:
    """Lo que dice el etc/lists.json de la Mac. Lo dañado o desconocido se ignora: se rearma con las listas de etc/lists.

    Las entradas válidas de las cinco listas se conservan; un nombre que no es de las cinco o una forma que no se
    entiende se dejan de lado, sin aceptarlos ni dejar a la persona sin poder aplicar.
    """
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    version = document.get("version") if isinstance(document, dict) else None
    lists = document.get("lists") if isinstance(document, dict) else None
    if isinstance(version, bool) or version != 1 or not isinstance(lists, dict):
        return {}
    found: Dict[str, Dict[str, object]] = {}
    for name, entry in lists.items():
        if name not in lists_store.LISTS or not isinstance(entry, dict):
            continue
        if not isinstance(entry.get("date"), str) or not entry["date"]:
            continue
        found[name] = dict(entry)
    return found


def _lock(etc_fd: int) -> int:
    try:
        descriptor = os.open("own-list.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=etc_fd)
    except OSError as error:
        raise _Unsaved(f"No se pudo guardar ({_reason(error)}). Todo quedó como estaba.") from error
    deadline = time.monotonic() + LOCK_SECONDS
    try:
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return descriptor
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise _Unsaved("No se cambió nada: hay otro cambio en marcha. Espera un momento.") from None
                time.sleep(0.02)
    except BaseException:
        os.close(descriptor)
        raise


def _clean_stale(etc_fd: int) -> None:
    """Borra restos de un cambio que se cortó y devuelve a su lugar lo que quedó a medio cambiar."""
    if _kind(etc_fd, "lists") is None and _kind(etc_fd, "lists.old") == "dir":
        os.rename("lists.old", "lists", src_dir_fd=etc_fd, dst_dir_fd=etc_fd)
    for name in ("lists.new", "lists.old"):
        kind = _kind(etc_fd, name)
        if kind is None:
            continue
        if kind != "dir":
            raise _Refused(f"En etc/{name} hay algo que no es una carpeta. Quítalo y vuelve a intentarlo.")
        _remove_tree(etc_fd, name)
    kind = _kind(etc_fd, "lists.json.new")
    if kind is not None:
        if kind != "file":
            raise _Refused("En etc/lists.json.new hay algo que no es un archivo. Quítalo y vuelve a intentarlo.")
        os.unlink("lists.json.new", dir_fd=etc_fd)


def _apply_into(stage: str, root: str) -> Tuple[int, str]:
    commit, chosen, _document, files = _read_stage(stage)
    try:
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as error:
        raise _Refused(f"No se encontró la carpeta instalada {_quoted(root)}.") from error
    etc_fd = lock_fd = None
    try:
        try:
            etc_fd = os.open("etc", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        except FileNotFoundError:
            try:
                os.mkdir("etc", 0o755, dir_fd=root_fd)
                etc_fd = os.open("etc", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
            except OSError as error:
                raise _Unsaved(f"No se pudo guardar ({_reason(error)}). Todo quedó como estaba.") from error
        except OSError as error:
            raise _Refused(f"La carpeta etc de mac-code-guard es un enlace o no es una carpeta ({_reason(error)}).") from error
        lock_fd = _lock(etc_fd)
        _clean_stale(etc_fd)

        existing: Dict[str, bytes] = {}
        existing_info: Dict[str, os.stat_result] = {}
        had_lists = _kind(etc_fd, "lists") == "dir"
        if had_lists:
            lists_fd = os.open("lists", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=etc_fd)
            try:
                for name in os.listdir(lists_fd):
                    if name not in lists_store.LISTS:
                        raise _Refused(f"En etc/lists hay {_quoted(name)}, que no es una de las cinco listas.")
                for name in lists_store.LISTS:
                    found = _read_regular(lists_fd, name, lists_store.MAX_BYTES)
                    if found is not None:
                        existing[name], existing_info[name] = found
            finally:
                os.close(lists_fd)
        elif _kind(etc_fd, "lists") is not None:
            raise _Refused("La carpeta etc/lists de mac-code-guard es un enlace o no es una carpeta. No se cambió nada.")

        old_entries: Dict[str, Dict[str, object]] = {}
        manifest_kind = _kind(etc_fd, "lists.json")
        if manifest_kind == "file":
            try:
                found = _read_regular(etc_fd, "lists.json", MAX_APPLIED)
            except _Refused:  # dañado o demasiado grande: se rearma desde etc/lists
                found = None
            if found is not None:
                old_entries = _load_applied(found[0])
        elif manifest_kind is not None:
            raise _Refused("El etc/lists.json de mac-code-guard es un enlace o no es un archivo. No se cambió nada.")

        now = datetime.now().astimezone().replace(microsecond=0)
        now_text = now.isoformat()
        new_files: Dict[str, bytes] = {}
        new_entries: Dict[str, Dict[str, object]] = {}
        for name in lists_store.LISTS:
            if name in files:
                raw, info, entry = files[name]
                new_files[name] = raw
                new_entries[name] = {"date": now_text, "commit": commit, "sha256": info["sha256"],
                                     "count": info["count"], "version": entry["version"]}
            elif name in existing:
                new_files[name] = existing[name]
                old = old_entries.get(name)
                if old is not None:
                    new_entries[name] = old
                else:
                    raw = existing[name]
                    try:
                        info = lists_store.validate(name, raw)
                        sha, count, version = info["sha256"], info["count"], info["version"]
                    except lists_store.Invalid:
                        sha, count, version = hashlib.sha256(raw).hexdigest(), 0, None
                    when = datetime.fromtimestamp(existing_info[name].st_mtime).astimezone().replace(microsecond=0)
                    new_entries[name] = {"date": when.isoformat(), "commit": "", "sha256": sha, "count": count,
                                         "version": version}
        document = {"version": 1, "updated": now_text, "lists": new_entries}
        manifest = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

        new_fd = None
        try:
            os.mkdir("lists.new", 0o755, dir_fd=etc_fd)
            new_fd = os.open("lists.new", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=etc_fd)
            for name in lists_store.LISTS:
                if name in new_files:
                    _write_all(new_fd, name, new_files[name], 0o644)
            _write_all(etc_fd, "lists.json.new", manifest, 0o644)
        except OSError as error:
            raise _Unsaved(f"No se pudo guardar ({_reason(error)}). Todo quedó como estaba.") from error
        finally:
            if new_fd is not None:
                os.close(new_fd)

        try:
            if had_lists:
                os.rename("lists", "lists.old", src_dir_fd=etc_fd, dst_dir_fd=etc_fd)
            try:
                os.rename("lists.new", "lists", src_dir_fd=etc_fd, dst_dir_fd=etc_fd)
            except OSError:
                if had_lists:
                    os.rename("lists.old", "lists", src_dir_fd=etc_fd, dst_dir_fd=etc_fd)
                raise
            try:
                os.replace("lists.json.new", "lists.json", src_dir_fd=etc_fd, dst_dir_fd=etc_fd)
            except OSError:
                os.rename("lists", "lists.new", src_dir_fd=etc_fd, dst_dir_fd=etc_fd)
                if had_lists:
                    os.rename("lists.old", "lists", src_dir_fd=etc_fd, dst_dir_fd=etc_fd)
                raise
        except OSError as error:
            raise _Unsaved(f"No se pudo guardar ({_reason(error)}). Todo quedó como estaba.") from error

        notice = ""
        if had_lists:
            try:
                _remove_tree(etc_fd, "lists.old")
            except OSError:
                notice = " Quedó etc/lists.old, que se puede borrar con sudo."
        return 0, f"Se aplicaron las listas nuevas: {', '.join(chosen)}.{notice}"
    except (_Refused, _Unsaved):
        if etc_fd is not None:
            _discard_new(etc_fd)
        raise
    except OSError as error:
        if etc_fd is not None:
            _discard_new(etc_fd)
        raise _Unsaved(f"No se pudo guardar ({_reason(error)}). Todo quedó como estaba.") from error
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        if etc_fd is not None:
            os.close(etc_fd)
        os.close(root_fd)


def _discard_new(etc_fd: int) -> None:
    """Borra lo que esta corrida alcanzó a escribir, sin tocar lo que estaba instalado."""
    with contextlib.suppress(OSError):
        if _kind(etc_fd, "lists.new") == "dir":
            _remove_tree(etc_fd, "lists.new")
    with contextlib.suppress(OSError):
        if _kind(etc_fd, "lists.json.new") == "file":
            os.unlink("lists.json.new", dir_fd=etc_fd)


def apply(stage: str, root: str) -> int:
    """Aplica lo preparado en `stage` a la raíz instalada `root`. Imprime el resultado en una línea y devuelve el código."""
    try:
        code, message = _apply_into(stage, root)
    except _Refused as error:
        code, message = 1, str(error)
    except _Unsaved as error:
        code, message = 3, str(error)
    except OSError as error:
        code, message = 3, f"No se pudo guardar ({_reason(error)}). Todo quedó como estaba."
    except Exception as error:  # noqa: BLE001  (lo inesperado tampoco deja a medias)
        code, message = 3, f"No se pudo terminar ({_quoted(type(error).__name__)}). Todo quedó como estaba."
    print(message)
    return code


# --- La orden ---


def main(arguments: Sequence[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    if not arguments:
        sys.stderr.write(USAGE)
        return 2
    command, rest = arguments[0], list(arguments[1:])
    if command == "prepare":
        if any(argument.startswith("-") for argument in rest):
            result = _failed("No se entiende la orden. Uso: list_update.py prepare [NOMBRE…].")
            code = 2
        else:
            result = prepare(rest or None)
            code = 0 if result["ok"] else 1
        print(json.dumps(result, ensure_ascii=False))
        return code
    if command == "apply":
        if len(rest) != 2 or any(argument.startswith("-") for argument in rest):
            sys.stderr.write(USAGE_APPLY)
            return 2
        return apply(rest[0], rest[1])
    sys.stderr.write(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
