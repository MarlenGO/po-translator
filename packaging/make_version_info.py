"""Свойства файла PO Translator.exe (вкладка «Подробно»): версия и название."""
import sys
from pathlib import Path

version = sys.argv[1] if len(sys.argv) > 1 else "0.0.0"
parts = (version.split(".") + ["0", "0", "0", "0"])[:4]
nums = ", ".join(str(int(p)) for p in parts)
text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({nums}), prodvers=({nums}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041904B0', [
      StringStruct('CompanyName', 'MarlenGO'),
      StringStruct('FileDescription', 'PO Translator — перевод .po-файлов ELMA365'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('InternalName', 'PO Translator'),
      StringStruct('OriginalFilename', 'PO Translator.exe'),
      StringStruct('ProductName', 'PO Translator'),
      StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1049, 1200])])
  ]
)
"""
Path(__file__).with_name("version_info.txt").write_text(text, encoding="utf-8")
