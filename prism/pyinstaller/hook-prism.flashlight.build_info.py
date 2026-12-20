from pathlib import Path

from PyInstaller.utils.hooks import get_module_file_attribute

# Optional generated module, imported with importlib
module_file = get_module_file_attribute("prism")
assert module_file is not None

if Path(module_file).with_name("_build_info.py").is_file():
    hiddenimports = ["prism._build_info"]
