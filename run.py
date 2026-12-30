import os
import sys

if sys.version_info < (3, 11):
    sys.exit("Xeno360 needs Python 3.11 or newer.")

from launcher.project import portable_home
if home := portable_home():                    # the installer script asks the environment
    os.environ["XENO360_HOME"] = str(home)

if sys.platform != "win32" and "XENO360_TEST" not in os.environ:
    sys.exit("Xeno360 is for Windows.")

if len(sys.argv) > 1:
    from launcher.toolchain import command_line
    sys.exit(command_line(sys.argv[1:]))


def report(error: BaseException):
    """Without a console nobody would see why the launcher did not open."""
    import traceback
    from launcher.project import default_home
    log = default_home() / "launcher-error.log"
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("".join(traceback.format_exception(error)), "utf-8")
    except OSError:
        pass
    text = f"Xeno360 could not start.\n\n{type(error).__name__}: {error}\n\nThe details are in {log}"
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "Xeno360", 0x10)
    else:
        print(text, file=sys.stderr)


try:
    from launcher.app import main
    code = main()
except Exception as error:
    report(error)
    code = 1
sys.exit(code)
