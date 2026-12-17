#!/usr/bin/env python3

import configparser
import io
import os
import re
import sys
import tempfile
import uuid

from pathlib import Path

from PyQt6.QtCore import (
    QLibraryInfo,
    QLocale,
    Qt,
    QTranslator,
)

from PyQt6.QtGui import QIcon

from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStyle,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)


# ============================================================
# Paths
# ============================================================

CONFIG_HOME = Path(
    os.environ.get("XDG_CONFIG_HOME")
    or Path.home() / ".config"
)

AUTOSTART_DIR = CONFIG_HOME / "autostart"

SYSTEM_CONFIG_DIRS = [
    Path(directory)
    for directory in (
        os.environ.get("XDG_CONFIG_DIRS")
        or "/etc/xdg"
    ).split(":")
    if directory
]

SYSTEM_AUTOSTART_DIRS = [
    directory / "autostart"
    for directory in SYSTEM_CONFIG_DIRS
]


# ============================================================
# Translations
# ============================================================

def install_translations(app):
    locale = QLocale.system()
    translators = []

    qt_translator = QTranslator(app)

    qt_path = QLibraryInfo.path(
        QLibraryInfo.LibraryPath.TranslationsPath
    )

    if qt_translator.load(
        locale,
        "qtbase",
        "_",
        qt_path
    ):
        app.installTranslator(qt_translator)
        translators.append(qt_translator)

    translator = QTranslator(app)

    directories = [
        Path(__file__).resolve().parent
        / "translations",

        Path(sys.prefix)
        / "share/qutaq-autostart/translations",

        Path(
            "/usr/local/share/qutaq-autostart/translations"
        ),

        Path(
            "/usr/share/qutaq-autostart/translations"
        ),
    ]

    for directory in directories:
        if translator.load(
            locale,
            "autostart",
            "_",
            str(directory)
        ):
            app.installTranslator(translator)
            translators.append(translator)
            break

    return translators


# ============================================================
# Icons
# ============================================================

def get_icon(names, fallback):
    for name in names:
        icon = QIcon.fromTheme(name)

        if not icon.isNull():
            return icon

    return QApplication.style().standardIcon(
        fallback
    )


def get_application_icon(name):
    if name:
        if os.path.isabs(name):
            icon = QIcon(name)
        else:
            icon = QIcon.fromTheme(name)

        if not icon.isNull():
            return icon

    return get_icon(
        ["application-x-executable"],
        QStyle.StandardPixmap.SP_FileIcon
    )


# ============================================================
# Desktop Entry helpers
# ============================================================

def create_parser():
    parser = configparser.ConfigParser(
        interpolation=None,
        delimiters=("=",),
        comment_prefixes=("#",),
        strict=False,
        empty_lines_in_values=False,
    )

    parser.optionxform = str

    return parser


def read_desktop_file(path):
    parser = create_parser()

    with path.open(
        "r",
        encoding="utf-8"
    ) as file:
        parser.read_file(file)

    if not parser.has_section("Desktop Entry"):
        raise ValueError("Invalid desktop file")

    return parser


def write_desktop_file(path, parser):
    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    buffer = io.StringIO()

    parser.write(
        buffer,
        space_around_delimiters=False
    )

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            delete=False
        ) as file:

            temporary_path = Path(file.name)

            file.write(buffer.getvalue())
            file.flush()

            os.fsync(file.fileno())

        os.chmod(temporary_path, 0o644)

        os.replace(
            temporary_path,
            path
        )

    finally:
        if temporary_path is not None:
            temporary_path.unlink(
                missing_ok=True
            )


def decode_desktop_string(value):
    replacements = {
        "s": " ",
        "n": "\n",
        "t": "\t",
        "r": "\r",
        "\\": "\\",
    }

    return re.sub(
        r"\\([sntr\\])",
        lambda match: replacements[match.group(1)],
        value
    )


def encode_desktop_string(value):
    return (
        value
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("\r", "\\r")
    )


def localized_value(section, key, default=""):
    locale = QLocale.system().name()

    language = locale.split("_")[0]

    for candidate in (
        f"{key}[{locale}]",
        f"{key}[{language}]",
        key
    ):
        if candidate in section:
            return decode_desktop_string(
                section[candidate]
            )

    return default


def set_localized_value(section, key, value):
    encoded = encode_desktop_string(value)

    section[key] = encoded

    locale = QLocale.system().name()
    language = locale.split("_")[0]

    for candidate in (
        f"{key}[{locale}]",
        f"{key}[{language}]"
    ):
        if candidate in section:
            section[candidate] = encoded


def is_hidden(section):
    return (
        section.get("Hidden", "false")
        .strip()
        .lower() == "true"
    )


def quote_executable(path):
    path = str(path).replace("%", "%%")

    path = (
        path
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("`", "\\`")
        .replace("$", "\\$")
    )

    return f'"{path}"'


# ============================================================
# Autostart entry
# ============================================================

class AutostartEntry:
    def __init__(
        self,
        filename,
        path,
        parser,
        system_path=None
    ):
        self.filename = filename
        self.path = path
        self.parser = parser
        self.system_path = system_path

    @property
    def section(self):
        return self.parser["Desktop Entry"]

    @property
    def name(self):
        return localized_value(
            self.section,
            "Name",
            self.filename
        )

    @property
    def command(self):
        return decode_desktop_string(
            self.section.get("Exec", "")
        )

    @property
    def comment(self):
        return localized_value(
            self.section,
            "Comment"
        )

    @property
    def icon(self):
        return decode_desktop_string(
            self.section.get("Icon", "")
        )

    @property
    def enabled(self):
        return not is_hidden(self.section)

    @property
    def user_path(self):
        return AUTOSTART_DIR / self.filename

    @property
    def is_system(self):
        return self.system_path is not None

    def save(self):
        write_desktop_file(
            self.user_path,
            self.parser
        )

        self.path = self.user_path

    def set_enabled(self, enabled):
        self.section["Hidden"] = (
            "false" if enabled else "true"
        )

        self.save()


# ============================================================
# Autostart manager
# ============================================================

class AutostartManager:
    @staticmethod
    def load_entries():
        system_files = {}
        user_files = {}
        entries = []

        # Earlier XDG directories have higher priority.

        for directory in SYSTEM_AUTOSTART_DIRS:
            if not directory.is_dir():
                continue

            for path in sorted(
                directory.glob("*.desktop")
            ):
                system_files.setdefault(
                    path.name,
                    path
                )

        if AUTOSTART_DIR.is_dir():
            for path in sorted(
                AUTOSTART_DIR.glob("*.desktop")
            ):
                user_files[path.name] = path

        filenames = (
            set(system_files)
            | set(user_files)
        )

        for filename in filenames:
            system_path = system_files.get(
                filename
            )

            path = user_files.get(
                filename,
                system_path
            )

            try:
                parser = read_desktop_file(path)

                section = parser["Desktop Entry"]

                if (
                    section.get(
                        "Type",
                        "Application"
                    ) != "Application"
                ):
                    continue

                # Some disabled overrides contain
                # only Hidden=true.

                if (
                    system_path is not None
                    and path != system_path
                    and is_hidden(section)
                    and not section.get("Exec")
                ):
                    system_parser = read_desktop_file(
                        system_path
                    )

                    system_section = system_parser[
                        "Desktop Entry"
                    ]

                    for key, value in (
                        system_section.items()
                    ):
                        if key not in section:
                            section[key] = value

                entries.append(
                    AutostartEntry(
                        filename,
                        path,
                        parser,
                        system_path
                    )
                )

            except (
                OSError,
                ValueError,
                configparser.Error
            ) as error:

                print(
                    f"{path}: {error}",
                    file=sys.stderr
                )

        entries.sort(
            key=lambda entry: entry.name.casefold()
        )

        return entries

    @staticmethod
    def create_entry(
        name,
        command,
        comment
    ):
        filename = (
            "qutaq-"
            + uuid.uuid4().hex
            + ".desktop"
        )

        parser = create_parser()

        parser["Desktop Entry"] = {
            "Type": "Application",
            "Name": encode_desktop_string(name),
            "Exec": encode_desktop_string(command),
            "Comment": encode_desktop_string(comment),
            "Icon": "application-x-executable",
            "Terminal": "false",
            "Hidden": "false",
        }

        entry = AutostartEntry(
            filename,
            AUTOSTART_DIR / filename,
            parser
        )

        entry.save()

        return entry

    @staticmethod
    def remove_entry(entry):
        if entry.is_system:
            # Never delete files from /etc/xdg.
            # Disable using a user override.

            entry.set_enabled(False)

        else:
            entry.user_path.unlink(
                missing_ok=True
            )


# ============================================================
# Add / Edit dialog
# ============================================================

class ApplicationDialog(QDialog):
    def __init__(
        self,
        parent=None,
        entry=None
    ):
        super().__init__(parent)

        self.setWindowTitle(
            self.tr("Edit Startup Application")
            if entry
            else self.tr("Add Startup Application")
        )

        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )

        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)

        form = QFormLayout()

        self.name_edit = QLineEdit()

        self.command_edit = QLineEdit()

        self.comment_edit = QLineEdit()

        form.addRow(
            self.tr("Name:"),
            self.name_edit
        )

        command_layout = QHBoxLayout()

        command_layout.addWidget(
            self.command_edit
        )

        browse_button = QPushButton(
            self.tr("Browse...")
        )

        browse_button.clicked.connect(
            self.browse_command
        )

        command_layout.addWidget(
            browse_button
        )

        form.addRow(
            self.tr("Command:"),
            command_layout
        )

        form.addRow(
            self.tr("Comment:"),
            self.comment_edit
        )

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )

        buttons.accepted.connect(
            self.validate_and_accept
        )

        buttons.rejected.connect(
            self.reject
        )

        layout.addWidget(buttons)

        if entry is not None:
            self.name_edit.setText(
                entry.name
            )

            self.command_edit.setText(
                entry.command
            )

            self.comment_edit.setText(
                entry.comment
            )

    def browse_command(self):
        filename, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Select Executable"),
            "/usr/bin"
        )

        if filename:
            self.command_edit.setText(
                quote_executable(filename)
            )

            if not self.name_edit.text():
                self.name_edit.setText(
                    Path(filename).name
                )

    def validate_and_accept(self):
        if not self.name_edit.text().strip():
            QMessageBox.warning(
                self,
                self.tr("Invalid Application"),
                self.tr("Enter an application name.")
            )

            self.name_edit.setFocus()
            return

        if not self.command_edit.text().strip():
            QMessageBox.warning(
                self,
                self.tr("Invalid Application"),
                self.tr("Enter a startup command.")
            )

            self.command_edit.setFocus()
            return

        self.accept()

    def get_values(self):
        return (
            self.name_edit.text().strip(),
            self.command_edit.text().strip(),
            self.comment_edit.text().strip(),
        )


# ============================================================
# Main window
# ============================================================

class AutostartWindow(QWidget):
    def __init__(self):
        super().__init__()

        self.entries = {}

        self.setWindowTitle(
            self.tr("Startup Applications")
        )

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )

        self.setWindowFlag(
            Qt.WindowType.WindowMinimizeButtonHint,
            False
        )

        self.setWindowFlag(
            Qt.WindowType.WindowMaximizeButtonHint,
            False
        )

        self.setMinimumSize(520, 360)
        self.resize(620, 420)

        self.init_ui()
        self.load_entries()

    # --------------------------------------------------------
    # Interface
    # --------------------------------------------------------

    def init_ui(self):
        main_layout = QVBoxLayout(self)

        main_layout.setContentsMargins(
            14, 14, 14, 14
        )

        main_layout.setSpacing(12)

        description = QLabel(
            self.tr(
                "Select applications to start "
                "automatically when you log in."
            )
        )

        description.setWordWrap(True)

        main_layout.addWidget(description)

        content_layout = QHBoxLayout()

        self.tree = QTreeWidget()

        self.tree.setColumnCount(1)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(False)
        self.tree.setAlternatingRowColors(True)

        self.tree.itemChanged.connect(
            self.on_item_changed
        )

        self.tree.itemSelectionChanged.connect(
            self.update_buttons
        )

        self.tree.itemDoubleClicked.connect(
            lambda item, column:
            self.edit_application()
        )

        content_layout.addWidget(
            self.tree,
            1
        )

        # Action buttons.

        buttons_layout = QVBoxLayout()

        self.add_button = QPushButton(
            self.tr("Add")
        )

        self.edit_button = QPushButton(
            self.tr("Edit")
        )

        self.remove_button = QPushButton(
            self.tr("Remove")
        )

        self.add_button.setIcon(
            get_icon(
                ["list-add"],
                QStyle.StandardPixmap.SP_FileDialogNewFolder
            )
        )

        self.edit_button.setIcon(
            get_icon(
                ["document-edit"],
                QStyle.StandardPixmap.SP_FileDialogDetailedView
            )
        )

        self.remove_button.setIcon(
            get_icon(
                ["list-remove"],
                QStyle.StandardPixmap.SP_TrashIcon
            )
        )

        self.add_button.clicked.connect(
            self.add_application
        )

        self.edit_button.clicked.connect(
            self.edit_application
        )

        self.remove_button.clicked.connect(
            self.remove_application
        )

        buttons_layout.addWidget(
            self.add_button
        )

        buttons_layout.addWidget(
            self.edit_button
        )

        buttons_layout.addWidget(
            self.remove_button
        )

        buttons_layout.addStretch()

        content_layout.addLayout(
            buttons_layout
        )

        main_layout.addLayout(
            content_layout,
            1
        )

        # Information about selected application.

        self.details_label = QLabel()

        self.details_label.setTextFormat(
            Qt.TextFormat.PlainText
        )

        self.details_label.setWordWrap(True)

        self.details_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        main_layout.addWidget(
            self.details_label
        )

        # Close button.

        bottom_layout = QHBoxLayout()

        bottom_layout.addStretch()

        close_button = QPushButton(
            self.tr("Close")
        )

        close_button.clicked.connect(
            self.close
        )

        bottom_layout.addWidget(
            close_button
        )

        main_layout.addLayout(
            bottom_layout
        )

    # --------------------------------------------------------
    # Load applications
    # --------------------------------------------------------

    def load_entries(self, selected_filename=None):
        self.tree.blockSignals(True)

        try:
            self.tree.clear()
            self.entries.clear()

            selected_item = None

            for entry in (
                AutostartManager.load_entries()
            ):
                self.entries[
                    entry.filename
                ] = entry

                item = QTreeWidgetItem()

                item.setText(
                    0,
                    entry.name
                )

                item.setIcon(
                    0,
                    get_application_icon(
                        entry.icon
                    )
                )

                item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    entry.filename
                )

                item.setFlags(
                    item.flags()
                    | Qt.ItemFlag.ItemIsUserCheckable
                )

                item.setCheckState(
                    0,
                    Qt.CheckState.Checked
                    if entry.enabled
                    else Qt.CheckState.Unchecked
                )

                item.setToolTip(
                    0,
                    entry.command
                )

                self.tree.addTopLevelItem(
                    item
                )

                if (
                    entry.filename
                    == selected_filename
                ):
                    selected_item = item

            if selected_item is not None:
                self.tree.setCurrentItem(
                    selected_item
                )

            elif self.tree.topLevelItemCount():
                self.tree.setCurrentItem(
                    self.tree.topLevelItem(0)
                )

        finally:
            self.tree.blockSignals(False)

        self.update_buttons()

    # --------------------------------------------------------
    # Selected application
    # --------------------------------------------------------

    def selected_entry(self):
        item = self.tree.currentItem()

        if item is None:
            return None

        filename = item.data(
            0,
            Qt.ItemDataRole.UserRole
        )

        return self.entries.get(
            filename
        )

    def update_buttons(self):
        entry = self.selected_entry()

        self.edit_button.setEnabled(
            entry is not None
        )

        self.remove_button.setEnabled(
            entry is not None
        )

        if entry is None:
            self.details_label.clear()
            return

        if entry.is_system:
            source = self.tr(
                "System application"
            )
        else:
            source = self.tr(
                "User application"
            )

        details = self.tr(
            "Command: {command}\n"
            "Source: {source}"
        ).format(
            command=entry.command,
            source=source
        )

        if entry.comment:
            details += "\n" + entry.comment

        self.details_label.setText(
            details
        )

    # --------------------------------------------------------
    # Enable / Disable
    # --------------------------------------------------------

    def on_item_changed(self, item, column):
        if column != 0:
            return

        filename = item.data(
            0,
            Qt.ItemDataRole.UserRole
        )

        entry = self.entries.get(
            filename
        )

        if entry is None:
            return

        enabled = (
            item.checkState(0)
            == Qt.CheckState.Checked
        )

        if enabled == entry.enabled:
            return

        try:
            entry.set_enabled(enabled)

        except Exception as error:
            self.show_error(error)

            self.load_entries(filename)

    # --------------------------------------------------------
    # Add
    # --------------------------------------------------------

    def add_application(self):
        dialog = ApplicationDialog(self)

        if (
            dialog.exec()
            != QDialog.DialogCode.Accepted
        ):
            return

        name, command, comment = (
            dialog.get_values()
        )

        try:
            entry = AutostartManager.create_entry(
                name,
                command,
                comment
            )

            self.load_entries(
                entry.filename
            )

        except Exception as error:
            self.show_error(error)

    # --------------------------------------------------------
    # Edit
    # --------------------------------------------------------

    def edit_application(self):
        entry = self.selected_entry()

        if entry is None:
            return

        dialog = ApplicationDialog(
            self,
            entry
        )

        if (
            dialog.exec()
            != QDialog.DialogCode.Accepted
        ):
            return

        name, command, comment = (
            dialog.get_values()
        )

        try:
            set_localized_value(
                entry.section,
                "Name",
                name
            )

            entry.section["Exec"] = (
                encode_desktop_string(command)
            )

            set_localized_value(
                entry.section,
                "Comment",
                comment
            )

            entry.save()

            self.load_entries(
                entry.filename
            )

        except Exception as error:
            self.show_error(error)

            self.load_entries(
                entry.filename
            )

    # --------------------------------------------------------
    # Remove
    # --------------------------------------------------------

    def remove_application(self):
        entry = self.selected_entry()

        if entry is None:
            return

        if entry.is_system:
            message = self.tr(
                "\"{name}\" is a system startup "
                "application.\n\n"
                "It will be disabled instead of "
                "being deleted.\n\n"
                "Do you want to continue?"
            ).format(name=entry.name)

        else:
            message = self.tr(
                "Remove \"{name}\" from startup "
                "applications?"
            ).format(name=entry.name)

        result = QMessageBox.question(
            self,
            self.tr("Remove Startup Application"),
            message,
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if (
            result
            != QMessageBox.StandardButton.Yes
        ):
            return

        try:
            AutostartManager.remove_entry(
                entry
            )

            self.load_entries()

        except Exception as error:
            self.show_error(error)

    # --------------------------------------------------------
    # Error message
    # --------------------------------------------------------

    def show_error(self, error):
        QMessageBox.critical(
            self,
            self.tr("Autostart Error"),
            self.tr(
                "Failed to save startup settings:"
                "\n{error}"
            ).format(error=str(error))
        )


# ============================================================
# Main
# ============================================================

def main():
    app = QApplication(sys.argv)

    app.setApplicationName(
        "Qutaq Autostart"
    )

    app.setApplicationVersion(
        "0.1.0"
    )

    app.setDesktopFileName(
        "qutaq-autostart"
    )

    translators = install_translations(app)

    icon = get_icon(
        [
            "preferences-system-session",
            "system-run",
            "preferences-system",
        ],
        QStyle.StandardPixmap.SP_ComputerIcon
    )

    app.setWindowIcon(icon)

    window = AutostartWindow()

    window.setWindowIcon(icon)

    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())