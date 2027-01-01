"""Borra del motor las imágenes del sandbox, para desinstalar. Lo corre install/uninstall.zsh.

Uso: sandbox_remove.py PROGRAMA  (la ruta del programa `container`; quien lo llama la dice, y una prueba pasa uno simulado)

Dice cuánto se liberó, o nada si no había imágenes. Sale con 1 si no se pudo mirar o alguna quedó.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]

import apple_container  # noqa: E402


def main(argv):
    if len(argv) != 1 or not os.path.isabs(argv[0]):
        sys.stderr.write("Uso: sandbox_remove.py PROGRAMA\n")
        return 2
    done = apple_container.CLI("", container=argv[0]).delete_images()
    if done is None:
        return 1
    count, freed = done
    if count:
        size = f"{freed / 1e9:.1f} GB".replace(".", ",") if freed >= 1e9 else f"{freed / 1e6:.0f} MB"
        sys.stdout.write("se borró la imagen del sandbox" + (f", que ocupaba {size}" if freed else "") + ".\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
