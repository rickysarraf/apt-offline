#!/bin/sh
# Todo : after adding a new UI file to dialog, also add
#        its corresponding Ui_ script generator here
#

echo "Compiling Ui files"

for each_file in *.ui;
do
	filename=$(echo $each_file | cut -d "." -f1)
	echo "Compiling file $each_file into Ui_$filename.py";
	pyuic6 $each_file -o Ui_$filename.py || exit 1
	# Fix PyQt6 API changes in generated files
	# setTabStopWidth was renamed to setTabStopDistance in PyQt6
	sed -i 's/\.setTabStopWidth(/.setTabStopDistance(/g' Ui_$filename.py
	if grep -q 'include location="resources.qrc"' "$each_file" && ! grep -q 'import resources_rc' "Ui_$filename.py"; then
		echo 'from apt_offline_gui import resources_rc' >> "Ui_$filename.py"
	fi
done

echo "Compiling Resources files"
# PyQt6 dropped pyrcc6. Qt's rcc -g python writes a PySide6 import,
# which is rewritten to PyQt6 below.
# /usr/bin/rcc on Debian is qtchooser and still defaults to Qt 5, so a
# bare rcc must not win over the Qt 6 compiler.

compile_with() {
	if "$@" -g python -o resources_rc.py resources.qrc; then
		return 0
	fi
	rm -f resources_rc.py
	return 1
}

RCC_COMPILED=false
if [ -x /usr/lib/qt6/libexec/rcc ] && compile_with /usr/lib/qt6/libexec/rcc; then
	RCC_COMPILED=true
elif command -v rcc-qt6 >/dev/null 2>&1 && compile_with rcc-qt6; then
	RCC_COMPILED=true
elif [ -x /usr/lib/qt6/bin/rcc ] && compile_with /usr/lib/qt6/bin/rcc; then
	RCC_COMPILED=true
elif command -v rcc >/dev/null 2>&1 && QT_SELECT=qt6 rcc -v >/dev/null 2>&1 && compile_with env QT_SELECT=qt6 rcc; then
	RCC_COMPILED=true
elif command -v pyside6-rcc >/dev/null 2>&1 && pyside6-rcc resources.qrc -o resources_rc.py; then
	RCC_COMPILED=true
fi

if [ "$RCC_COMPILED" != true ] || [ ! -s resources_rc.py ]; then
	echo "error: could not compile resources.qrc into resources_rc.py" >&2
	echo "Install the Qt 6 resource compiler (Debian: qt6-base-dev-tools)." >&2
	echo "A bare rcc on PATH is not enough: Debian's /usr/bin/rcc is qtchooser and still looks for Qt 5." >&2
	rm -f resources_rc.py
	exit 1
fi

# rcc -g python and pyside6-rcc both import PySide6.
sed -i \
	-e 's/from PySide6 import QtCore/from PyQt6 import QtCore/' \
	-e 's/from PySide6\.QtCore import/from PyQt6.QtCore import/' \
	resources_rc.py
if grep -q 'PySide6' resources_rc.py; then
	echo "error: resources_rc.py still imports PySide6; the rcc python generator changed" >&2
	exit 1
fi
echo "Resources compiled and fixed for PyQt6"
echo "Done"
