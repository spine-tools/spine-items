######################################################################################################################
# Copyright (C) 2017-2022 Spine project consortium
# Copyright Spine Items contributors
# This file is part of Spine Items.
# Spine Items is free software: you can redistribute it and/or modify it under the terms of the GNU Lesser General
# Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option)
# any later version. This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
# without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU Lesser General
# Public License for more details. You should have received a copy of the GNU Lesser General Public License along with
# this program. If not, see <http://www.gnu.org/licenses/>.
######################################################################################################################

"""Provides OptionsWidget and subclasses for each tool type (julia, python, executable, gams)."""

from __future__ import annotations
from enum import Enum
import os
import sys
from typing import TYPE_CHECKING, Any
from PySide6.QtCore import QPoint, Slot
from PySide6.QtWidgets import (
    QWidget,
)
from spine_engine.utils.helpers import resolve_current_python_interpreter, resolve_default_julia_executable
from spine_items.commands import UpdateText
from spine_items.tool.utils import (
    ShellOptions,
    check_options,
    default_julia_execution_settings,
    default_python_execution_settings,
)
from spinetoolbox.config import JULIA_TOOL_EXECUTION_MODES, PYTHON_TOOL_EXECUTION_MODES
from spinetoolbox.helpers import (
    SealCommand,
    get_current_item,
    get_current_item_data,
    get_open_file_name_in_last_dir,
    restore_saved_julia_kernel,
    restore_saved_python_kernel,
    select_and_add_julia_executable,
    select_and_add_julia_project,
    select_and_add_python_interpreter,
    set_combobox_item_invalid_property,
    configure_long_text_comboboxes,
)
from spinetoolbox.widgets.custom_menus import JuliaContextMenu, PythonContextMenu
from spinetoolbox.widgets.custom_qwidgets import ComboListView
from spinetoolbox.widgets.notification import Notification

if TYPE_CHECKING:
    from PySide6.QtGui import QStandardItemModel
    from spine_items.tool.tool import Tool


COMMAND_ID_UPDATE_COMMAND = UpdateText.generate_unique_id()


class ToolExecutionMethod(Enum):
    DEFAULT = "default"
    DIRECT = "direct"
    JUPYTER = "jupyter"


SHELL_DISPLAY_NAMES = {
    ShellOptions.DIRECT: "Direct execution",
    ShellOptions.CMD: "Command Prompt",
    ShellOptions.POWERSHELL: "PowerShell",
    ShellOptions.BASH: "Bash",
}


class OptionsWidget(QWidget):
    def __init__(self, Ui_Form, models):
        super().__init__()
        self.ui = Ui_Form()
        self.ui.setupUi(self)
        self._models = models  # Execution models
        self._tool = None

    @property
    def tool(self):
        return self._tool

    @tool.setter
    def tool(self, tool: Tool):
        """tool property setter."""
        self._tool = tool

    @property
    def _project(self):
        return self.tool.project

    @property
    def settings(self):
        return self._project.app_settings

    @property
    def _logger(self):
        return self.tool.logger

    @property
    def exec_models(self):
        return self._models


class SharedToolOptionsWidget(OptionsWidget):
    """Superclass for Python and Julia Tool optional widgets."""

    def __init__(self, Ui_Form, models):
        """
        Args:
            Ui_Form (Form): Optional widget UI form
        """
        super().__init__(Ui_Form, models)

    def connect_signals(self):
        """Connects signals."""

    @staticmethod
    def set_combo_tooltip(combo):
        """Sets the item's tooltip for given combo box's selected item."""
        item = combo.model().item(combo.currentIndex())
        combo.setToolTip(item.toolTip())

    @staticmethod
    def _set_execution_method_combobox(combo, execution_method):
        """Sets given combobox selection according to given execution method."""
        index = combo.findData(execution_method)
        if index >= 0:
            combo.setCurrentIndex(index)

    @staticmethod
    def is_default_options(options):
        """Checks if given options dictionary is blank (default). Assumes that
        if one key is missing, then the other keys are missing as well."""
        return True if "use_jupyter_console" not in options.keys() else False

    def do_update_options_widget(self, options):
        raise NotImplementedError()

    def get_current_kernel_item_data(self, model: QStandardItemModel) -> dict[str, Any] | None:
        """Returns the item data from the currently selected kernel in the kernel combobox.
        Note: Make sure that both Python and Julia OptionsWidgets use the same name for the kernel combobox."""
        current_index = model.index(self.ui.comboBox_kernel_specs.currentIndex(), 0)
        if not current_index.isValid():
            return None
        item = model.itemFromIndex(current_index)
        return item.data()

    def get_executable(self):
        raise NotImplementedError()

    def get_kernel_name(self):
        raise NotImplementedError()

    def is_conda(self):
        raise NotImplementedError()


class PythonOptionsWidget(SharedToolOptionsWidget):
    def __init__(self, models):
        from ..ui.python_tool_options import Ui_Form  # pylint: disable=import-outside-toplevel

        super().__init__(Ui_Form, models)
        self._saved_python_kernel = None
        self.ui.comboBox_executable.setView(
            ComboListView(self.ui.comboBox_executable, self._show_python_interpreters_context_menu)
        )
        self.ui.comboBox_kernel_specs.setView(
            ComboListView(self.ui.comboBox_kernel_specs, self._show_python_kernel_context_menu)
        )
        configure_long_text_comboboxes([self.ui.comboBox_executable, self.ui.comboBox_kernel_specs])
        self.populate_execution_method_comboboxes()
        self.ui.comboBox_executable.setModel(self.exec_models.python_interpreters_model)
        self.ui.comboBox_kernel_specs.setModel(self.exec_models.python_kernel_model)
        self.connect_signals()

    def populate_execution_method_comboboxes(self):
        """Adds items to the Python execution method combobox."""
        self.ui.comboBox_python_execution_method.addItem(PYTHON_TOOL_EXECUTION_MODES[0], ToolExecutionMethod.DEFAULT)
        self.ui.comboBox_python_execution_method.addItem(PYTHON_TOOL_EXECUTION_MODES[1], ToolExecutionMethod.DIRECT)
        self.ui.comboBox_python_execution_method.addItem(PYTHON_TOOL_EXECUTION_MODES[2], ToolExecutionMethod.JUPYTER)

    def connect_signals(self):
        """Connects signals to slots."""
        super().connect_signals()
        self.ui.toolButton_browse_python.clicked.connect(self._on_add_python_interpreter_clicked)
        self.ui.comboBox_executable.activated.connect(self._update_executable)
        self.ui.comboBox_executable.customContextMenuRequested.connect(self._show_python_interpreters_context_menu)
        self.ui.comboBox_kernel_specs.activated.connect(self._update_python_kernel)
        self.ui.comboBox_kernel_specs.customContextMenuRequested.connect(self._show_python_kernel_context_menu)
        self.ui.comboBox_python_execution_method.activated.connect(self.activate_execution_method)

    @Slot(QPoint)
    def _show_python_interpreters_context_menu(self, pos, index=None):
        if not index:
            data = get_current_item_data(self.ui.comboBox_executable, self.exec_models.python_interpreters_model)
        else:
            item = self.exec_models.python_interpreters_model.itemFromIndex(index)
            data = item.data()
        global_pos = self.ui.comboBox_executable.mapToGlobal(pos)
        path = data["exe"]
        menu = PythonContextMenu(self.ui.comboBox_executable, self, self.exec_models, path, False, 0)
        menu.popup(global_pos)

    @Slot(QPoint)
    def _show_python_kernel_context_menu(self, pos, index=None):
        if not index:
            item = get_current_item(self.ui.comboBox_kernel_specs, self.exec_models.python_kernel_model)
        else:
            item = self.exec_models.python_kernel_model.itemFromIndex(index)
        global_pos = self.ui.comboBox_kernel_specs.mapToGlobal(pos)
        path = item.toolTip()
        is_conda = False if not item.data() else item.data()["is_conda"]
        menu = PythonContextMenu(self.ui.comboBox_kernel_specs, self, self.exec_models, path, is_conda, 1)
        menu.popup(global_pos)

    def reload_python_kernels(self):
        conda = self.tool.specification().qsettings.value("appSettings/condaPath", defaultValue="")
        self._saved_python_kernel = self.get_kernel_name()
        self.exec_models.start_fetching_python_kernels(finalize_slot=self._on_python_kernels_reloaded, conda=conda)

    @Slot()
    def _on_python_kernels_reloaded(self):
        restore_saved_python_kernel(self, self.exec_models, self.ui.comboBox_kernel_specs, self._saved_python_kernel)
        self._saved_python_kernel = None

    @Slot(bool)
    def _on_add_python_interpreter_clicked(self, _=False):
        self._block_signals(True)
        try:
            select_and_add_python_interpreter(self.ui.comboBox_executable, self.exec_models, self._project.toolbox())
        finally:
            self._block_signals(False)
        self._update_executable(self.ui.comboBox_executable.currentIndex())

    @Slot(int)
    def _update_executable(self, _row):
        self.tool.update_options({"executable": self.get_executable()})

    @Slot(int)
    def _update_python_kernel(self, _row):
        self.tool.update_options({"kernel_spec_name": self.get_kernel_name(), "env": self.is_conda()})

    @Slot(int)
    def activate_execution_method(self, ind):
        self.ui.stackedWidget_python_options.setCurrentIndex(ind)
        method = self.ui.comboBox_python_execution_method.currentData()
        if method == ToolExecutionMethod.DEFAULT:
            self._set_default_execution_options()
        elif method == ToolExecutionMethod.DIRECT:
            self.tool.update_options(
                {
                    "use_jupyter_console": False,
                    "executable": self.get_executable(),
                    "kernel_spec_name": self.get_kernel_name(),
                    "env": self.is_conda(),
                }
            )
        elif method == ToolExecutionMethod.JUPYTER:
            self.tool.update_options(
                {
                    "use_jupyter_console": True,
                    "executable": self.get_executable(),
                    "kernel_spec_name": self.get_kernel_name(),
                    "env": self.is_conda(),
                }
            )
        else:
            raise RuntimeError(f"Unknown Python execution method [{method}]")

    def _set_default_execution_options(self):
        """Removes execution settings from tool options. The whole thing is not cleared because tool options
        may contain other keys that are still needed. Eg. Julia options has the 'julia_sysimage' key."""
        keys_to_remove = ["kernel_spec_name", "env", "use_jupyter_console", "executable"]
        self.tool.update_options(remove_keys=keys_to_remove)

    def do_update_options_widget(self, options: dict):
        """Updates the options widgets according to given options."""
        self._block_signals(True)
        # Update Default page
        if self.is_default_options(options):
            options = default_python_execution_settings(self.tool.specification().qsettings)
            self._set_python_execution_method_ui(ToolExecutionMethod.DEFAULT)
            if options["use_jupyter_console"]:
                self.ui.label_execution_method.setText("Jupyter kernel")
                self.ui.label_interpreter_or_kernel.setText(options["kernel_spec_name"])
            else:
                self.ui.label_execution_method.setText("Python interpreter")
                executable = options["executable"]
                if executable == "":
                    executable = resolve_current_python_interpreter()
                executable = executable.replace("/", os.sep)
                self.ui.label_interpreter_or_kernel.setText(executable)
            self._block_signals(False)
            return
        # Update Jupyter kernel & Python interpreter pages
        if options["use_jupyter_console"]:
            self._set_python_execution_method_ui(ToolExecutionMethod.JUPYTER)
            kernel_index = self.exec_models.find_python_kernel_index(options["kernel_spec_name"])
            if not kernel_index.isValid():
                kernel_index = self.exec_models.python_kernel_model.index(0, 0)
            self.ui.comboBox_kernel_specs.setCurrentIndex(kernel_index.row())
            self.set_combo_tooltip(self.ui.comboBox_kernel_specs)
        else:
            # Python interpreter page
            self._set_python_execution_method_ui(ToolExecutionMethod.DIRECT)
            exec_index = self.exec_models.find_python_interpreter_index(options["executable"])
            if not exec_index.isValid():
                exec_index = self.exec_models.python_interpreters_model.index(0, 0)
            self.ui.comboBox_executable.setCurrentIndex(exec_index.row())
            self.set_combo_tooltip(self.ui.comboBox_executable)
            interpreter_item = self.exec_models.python_interpreters_model.itemFromIndex(exec_index)
            set_combobox_item_invalid_property(self.ui.comboBox_executable, interpreter_item)
        self._block_signals(False)

    def _block_signals(self, block: bool):
        self.ui.comboBox_python_execution_method.blockSignals(block)
        self.ui.comboBox_executable.blockSignals(block)
        self.ui.comboBox_kernel_specs.blockSignals(block)

    def _set_python_execution_method_ui(self, method: ToolExecutionMethod):
        """Sets comboBox selection and stackedWidget page according to given method.
        Keeps comboBox selection and shown stackedWidget page synchronized."""
        self._set_execution_method_combobox(self.ui.comboBox_python_execution_method, method)
        index = self.ui.comboBox_python_execution_method.findData(method)
        self.ui.stackedWidget_python_options.setCurrentIndex(index)

    def get_executable(self) -> str:
        """Returns the Python executable path of the currently selected item in the combobox.
        Sets the combobox current item red if the path doesn't exist."""
        combo = self.ui.comboBox_executable
        model = combo.model()
        current_index = model.index(combo.currentIndex(), 0)
        item = model.itemFromIndex(current_index)
        set_combobox_item_invalid_property(combo, item)
        if not current_index.isValid():
            return ""
        return item.data()["exe"]

    def get_kernel_name(self) -> str:
        """Returns the selected Python kernel name in the combobox."""
        data = self.get_current_kernel_item_data(self.exec_models.python_kernel_model)
        if not data:
            return ""
        return data["kernel_name"]

    def is_conda(self) -> str:
        """Returns 'conda' if currently selected kernel item is a conda kernel. Returns an empty string otherwise."""
        data = self.get_current_kernel_item_data(self.exec_models.python_kernel_model)
        if not data:
            return ""
        return "conda" if data["is_conda"] else ""


class JuliaOptionsWidget(SharedToolOptionsWidget):
    def __init__(self, models):
        from ..ui.julia_tool_options import Ui_Form  # pylint: disable=import-outside-toplevel

        super().__init__(Ui_Form, models)
        self._saved_julia_kernel = None
        self.ui.comboBox_executable.setView(
            ComboListView(self.ui.comboBox_executable, self._show_julia_executables_context_menu)
        )
        self.ui.comboBox_julia_project.setView(
            ComboListView(self.ui.comboBox_julia_project, self._show_julia_projects_context_menu)
        )
        self.ui.comboBox_kernel_specs.setView(
            ComboListView(self.ui.comboBox_kernel_specs, self._show_julia_kernel_context_menu)
        )
        configure_long_text_comboboxes(
            [self.ui.comboBox_executable, self.ui.comboBox_julia_project, self.ui.comboBox_kernel_specs]
        )
        self.populate_execution_method_combobox()
        self.ui.comboBox_executable.setModel(self.exec_models.julia_executables_model)
        self.ui.comboBox_julia_project.setModel(self.exec_models.julia_projects_model)
        self.ui.comboBox_kernel_specs.setModel(self.exec_models.julia_kernel_model)
        self.connect_signals()

    def populate_execution_method_combobox(self):
        """Adds items to the Python execution method combobox."""
        self.ui.comboBox_julia_execution_method.addItem(JULIA_TOOL_EXECUTION_MODES[0], ToolExecutionMethod.DEFAULT)
        self.ui.comboBox_julia_execution_method.addItem(JULIA_TOOL_EXECUTION_MODES[1], ToolExecutionMethod.DIRECT)
        self.ui.comboBox_julia_execution_method.addItem(JULIA_TOOL_EXECUTION_MODES[2], ToolExecutionMethod.JUPYTER)

    def connect_signals(self):
        """Connects signals to slots."""
        super().connect_signals()
        self.ui.toolButton_browse_julia.clicked.connect(self._on_add_julia_executable_clicked)
        self.ui.toolButton_browse_julia_project.clicked.connect(self._on_add_julia_project_clicked)
        self.ui.toolButton_open_sysimage.clicked.connect(self._open_sysimage)
        self.ui.lineEdit_sysimage.editingFinished.connect(self._handle_sysimage_editing_finished)
        self.ui.comboBox_executable.activated.connect(self._update_executable)
        self.ui.comboBox_executable.customContextMenuRequested.connect(self._show_julia_executables_context_menu)
        self.ui.comboBox_julia_project.activated.connect(self._update_project)
        self.ui.comboBox_julia_project.customContextMenuRequested.connect(self._show_julia_projects_context_menu)
        self.ui.comboBox_kernel_specs.activated.connect(self._update_julia_kernel)
        self.ui.comboBox_kernel_specs.customContextMenuRequested.connect(self._show_julia_kernel_context_menu)
        self.ui.comboBox_julia_execution_method.activated.connect(self.activate_execution_method)

    @Slot(bool)
    def _open_sysimage(self, _checked=False):
        """Shows a file dialog where the user can select a julia sysimage."""
        ext = "dll" if sys.platform == "win32" else "so"
        sysimage_path, _ = get_open_file_name_in_last_dir(
            self.settings,
            "openJuliaSysimage",
            self,
            "Select Julia Sysimage",
            self._project.project_dir,
            f"Library (*.{ext})",
        )
        if not sysimage_path:
            return
        self.tool.update_options({"julia_sysimage": sysimage_path})

    @Slot()
    def _handle_sysimage_editing_finished(self):
        sysimage_path = self.ui.lineEdit_sysimage.text().strip()
        self.tool.update_options({"julia_sysimage": sysimage_path})

    @Slot(QPoint)
    def _show_julia_executables_context_menu(self, pos, index=None):
        if not index:
            data = get_current_item_data(self.ui.comboBox_executable, self.exec_models.julia_executables_model)
        else:
            item = self.exec_models.julia_executables_model.itemFromIndex(index)
            data = item.data()
        global_pos = self.ui.comboBox_executable.mapToGlobal(pos)
        path = data["exe"]
        menu = JuliaContextMenu(self.ui.comboBox_executable, self, self.exec_models, path, False, 0, "")
        menu.popup(global_pos)

    @Slot(QPoint)
    def _show_julia_projects_context_menu(self, pos, index=None):
        if not index:
            data = get_current_item_data(self.ui.comboBox_julia_project, self.exec_models.julia_projects_model)
        else:
            item = self.exec_models.julia_projects_model.itemFromIndex(index)
            data = item.data()
        global_pos = self.ui.comboBox_julia_project.mapToGlobal(pos)
        path = data["path"]
        current_julia_dir = self._solve_current_julia_dir()
        if not current_julia_dir:
            return
        menu = JuliaContextMenu(
            self.ui.comboBox_julia_project, self, self.exec_models, path, False, 1, current_julia_dir
        )
        menu.popup(global_pos)

    def _solve_current_julia_dir(self):
        data = get_current_item_data(self.ui.comboBox_executable, self.exec_models.julia_executables_model)
        if not data:
            Notification(self, "Select a valid Julia executable").show()
            return None
        selected_julia = data["exe"]
        if not selected_julia:
            path, _ = os.path.split(resolve_default_julia_executable())
        else:
            path, _ = os.path.split(selected_julia)
        if not os.path.exists(path):
            Notification(self, f"Invalid Julia selected. Path {path} doesn't exist").show()
            return None
        return path

    @Slot(QPoint)
    def _show_julia_kernel_context_menu(self, pos, index=None):
        if not index:
            item = get_current_item(self.ui.comboBox_kernel_specs, self.exec_models.julia_kernel_model)
        else:
            item = self.exec_models.julia_kernel_model.itemFromIndex(index)
        global_pos = self.ui.comboBox_kernel_specs.mapToGlobal(pos)
        path = item.toolTip()
        is_conda = False if not item.data() else item.data()["is_conda"]
        menu = JuliaContextMenu(self.ui.comboBox_kernel_specs, self, self.exec_models, path, is_conda, 2, "")
        menu.popup(global_pos)

    def reload_julia_kernels(self):
        conda = self.tool.specification().qsettings.value("appSettings/condaPath", defaultValue="")
        self._saved_julia_kernel = self.get_kernel_name()
        self.exec_models.start_fetching_julia_kernels(finalize_slot=self._on_julia_kernels_reloaded, conda=conda)

    @Slot()
    def _on_julia_kernels_reloaded(self):
        restore_saved_julia_kernel(self, self.exec_models, self.ui.comboBox_kernel_specs, self._saved_julia_kernel)
        self._saved_julia_kernel = None

    @Slot(bool)
    def _on_add_julia_executable_clicked(self, _=False):
        """Calls static method that shows a file browser for selecting a Julia path."""
        self._block_signals(True)
        try:
            select_and_add_julia_executable(self.ui.comboBox_executable, self.exec_models, self._project.toolbox())
        finally:
            self._block_signals(False)
        self._update_executable(self.ui.comboBox_executable.currentIndex())

    @Slot(bool)
    def _on_add_julia_project_clicked(self, _=False):
        """Calls static method that shows a folder browser for adding a Julia project."""
        self._block_signals(True)
        try:
            select_and_add_julia_project(self.ui.comboBox_julia_project, self.exec_models, self._project.toolbox())
        finally:
            self._block_signals(False)
        self._update_project(self.ui.comboBox_julia_project.currentIndex())

    @Slot(int)
    def _update_executable(self, _row):
        """Updates Julia executable."""
        self.tool.update_options({"executable": self.get_executable()})

    @Slot(int)
    def _update_project(self, _row):
        """Updates Julia project."""
        self.tool.update_options({"project": self.get_project()})

    @Slot(int)
    def _update_julia_kernel(self, _row):
        self.tool.update_options({"kernel_spec_name": self.get_kernel_name(), "env": self.is_conda()})

    @Slot(int)
    def activate_execution_method(self, ind):
        self.ui.stackedWidget_julia_options.setCurrentIndex(ind)
        method = self.ui.comboBox_julia_execution_method.currentData()
        if method == ToolExecutionMethod.DEFAULT:
            self._set_default_execution_options()
        elif method == ToolExecutionMethod.DIRECT:
            self.tool.update_options(
                {
                    "use_jupyter_console": False,
                    "executable": self.get_executable(),
                    "project": self.get_project(),
                    "kernel_spec_name": self.get_kernel_name(),
                    "env": self.is_conda(),
                }
            )
        elif method == ToolExecutionMethod.JUPYTER:
            self.tool.update_options(
                {
                    "use_jupyter_console": True,
                    "executable": self.get_executable(),
                    "project": self.get_project(),
                    "kernel_spec_name": self.get_kernel_name(),
                    "env": self.is_conda(),
                }
            )
        else:
            raise RuntimeError(f"Unknown Python execution method [{method}]")

    def _set_default_execution_options(self):
        """Removes execution settings from tool options. The whole dict is not cleared because tool._options
        may contain other keys that are still needed. Eg. Julia options has the 'julia_sysimage' key."""
        keys_to_remove = ["use_jupyter_console", "executable", "project", "kernel_spec_name", "env"]
        self.tool.update_options(remove_keys=keys_to_remove)

    def do_update_options_widget(self, options):
        self.ui.lineEdit_sysimage.setText(options.get("julia_sysimage", ""))
        self._block_signals(True)
        # Update Default page
        if self.is_default_options(options):
            options = default_julia_execution_settings(self.tool.specification().qsettings)
            self._set_julia_execution_method_ui(ToolExecutionMethod.DEFAULT)
            if options["use_jupyter_console"]:
                self.ui.label_execution_method.setText("Jupyter kernel")
                self.ui.label_executable_or_kernel.setText(options["kernel_spec_name"])
                self.ui.label_environment.setText("")
            else:
                self.ui.label_execution_method.setText("Julia executable & environment")
                executable = options["executable"]
                if executable == "":
                    executable = resolve_default_julia_executable()
                executable = executable.replace("/", os.sep)
                self.ui.label_executable_or_kernel.setText(executable)
                project = options["project"]
                if not project:
                    project = "Default Julia environment (@v1.x)"
                elif project == "@.":
                    project = "Current project environment (@.)"
                else:
                    project = project.replace("/", os.sep)
                self.ui.label_environment.setText(project)
            self._block_signals(False)
            return
        # Update Jupyter kernel & Julia executable/environment pages
        if options["use_jupyter_console"]:
            self._set_julia_execution_method_ui(ToolExecutionMethod.JUPYTER)
            kernel_index = self.exec_models.find_julia_kernel_index(options["kernel_spec_name"])
            if not kernel_index.isValid():
                kernel_index = self.exec_models.julia_kernel_model.index(0, 0)
            self.ui.comboBox_kernel_specs.setCurrentIndex(kernel_index.row())
            self.set_combo_tooltip(self.ui.comboBox_kernel_specs)
        else:
            self._set_julia_execution_method_ui(ToolExecutionMethod.DIRECT)
            exec_index = self.exec_models.find_julia_executable_index(options["executable"])
            if not exec_index.isValid():
                exec_index = self.exec_models.julia_executables_model.index(0, 0)
            self.ui.comboBox_executable.setCurrentIndex(exec_index.row())
            self.set_combo_tooltip(self.ui.comboBox_executable)
            executable_item = self.exec_models.julia_executables_model.itemFromIndex(exec_index)
            set_combobox_item_invalid_property(self.ui.comboBox_executable, executable_item)
            env_index = self.exec_models.find_julia_project_index(options["project"])
            if not env_index.isValid():
                env_index = self.exec_models.julia_projects_model.index(0, 0)
            self.ui.comboBox_julia_project.setCurrentIndex(env_index.row())
            self.set_combo_tooltip(self.ui.comboBox_julia_project)
            env_item = self.exec_models.julia_projects_model.itemFromIndex(env_index)
            set_combobox_item_invalid_property(self.ui.comboBox_julia_project, env_item)
        self._block_signals(False)

    def _block_signals(self, block):
        self.ui.comboBox_julia_execution_method.blockSignals(block)
        self.ui.comboBox_executable.blockSignals(block)
        self.ui.comboBox_julia_project.blockSignals(block)
        self.ui.comboBox_kernel_specs.blockSignals(block)

    def _set_julia_execution_method_ui(self, method: ToolExecutionMethod):
        """Sets comboBox selection and stackedWidget page according to given method.
        Keeps comboBox selection and shown stackedWidget page synchronized."""
        self._set_execution_method_combobox(self.ui.comboBox_julia_execution_method, method)
        index = self.ui.comboBox_julia_execution_method.findData(method)
        self.ui.stackedWidget_julia_options.setCurrentIndex(index)

    def get_executable(self) -> str:
        """Returns the Julia executable path of the currently selected item in the combobox.
        Sets the combobox current item red if the path doesn't exist."""
        combo = self.ui.comboBox_executable
        model = combo.model()
        current_index = model.index(combo.currentIndex(), 0)
        item = model.itemFromIndex(current_index)
        set_combobox_item_invalid_property(combo, item)
        if not current_index.isValid():
            return ""
        if not item.data():  # Happens when Julia is not in PATH and the julia_executables_model is empty
            return ""
        return item.data()["exe"]

    def get_project(self) -> str:
        """Returns the Julia project path of the currently selected item in the combobox.
        Set the combobox current item red if the path doesn't exist."""
        combo = self.ui.comboBox_julia_project
        model = combo.model()
        current_index = model.index(combo.currentIndex(), 0)
        item = model.itemFromIndex(current_index)
        set_combobox_item_invalid_property(combo, item)
        if not current_index.isValid():
            return ""
        return item.data()["path"]

    def get_kernel_name(self) -> str:
        """Returns the selected Julia kernel name in the combobox."""
        data = self.get_current_kernel_item_data(self.exec_models.julia_kernel_model)
        if not data:
            return ""
        return data["kernel_name"]

    def is_conda(self):
        """Returns 'conda' if currently selected kernel item is a conda kernel. Returns an empty string otherwise."""
        data = self.get_current_kernel_item_data(self.exec_models.julia_kernel_model)
        if not data:
            return ""
        return "conda" if data["is_conda"] else ""


class ExecutableOptionsWidget(OptionsWidget):
    def __init__(self, models):
        from ..ui.executable_tool_options import Ui_Form  # pylint: disable=import-outside-toplevel

        super().__init__(Ui_Form, models)
        self._init_shell_combobox()
        self.connect_signals()

    def _init_shell_combobox(self):
        availability = {
            ShellOptions.CMD: "Windows",
            ShellOptions.POWERSHELL: "Windows",
            ShellOptions.BASH: "Linux and macOS",
        }
        for shell in ShellOptions:
            self.ui.comboBox_shell.addItem(SHELL_DISPLAY_NAMES[shell], shell)
        supported_shells = (
            {ShellOptions.DIRECT, ShellOptions.CMD, ShellOptions.POWERSHELL}
            if sys.platform == "win32"
            else {ShellOptions.DIRECT, ShellOptions.BASH}
        )
        model = self.ui.comboBox_shell.model()
        for row in range(model.rowCount()):
            shell = self.ui.comboBox_shell.itemData(row)
            # Disable shells that are not compatible on the current platform
            if shell not in supported_shells:
                item = model.item(row)
                item.setEnabled(False)
                item.setToolTip(f"<p>{SHELL_DISPLAY_NAMES[shell]} is only available on {availability[shell]}</p>")

    def connect_signals(self):
        self.ui.lineEdit_command.textChanged.connect(self.update_executable_tool_command)
        self.ui.lineEdit_command.editingFinished.connect(self.seal_executable_tool_command)
        self.ui.comboBox_shell.activated.connect(self._update_shell)

    def do_update_options_widget(self, options: dict):
        options = check_options("executable", options, self.tool.logger)
        self._block_signals(True)
        self._set_combobox_shell_index(options["shell"])
        self.ui.lineEdit_command.setText(options["cmd"])
        self._block_signals(False)

    def _block_signals(self, block: bool):
        self.ui.comboBox_shell.blockSignals(block)
        self.ui.lineEdit_command.blockSignals(block)

    def _set_combobox_shell_index(self, shell: str):
        """Sets active index to shell comboBox based on given string."""
        index = self.ui.comboBox_shell.findData(ShellOptions(shell))
        if index >= 0:
            self.ui.comboBox_shell.setCurrentIndex(index)

    def get_shell(self) -> str:
        """Returns the current selected shell in the shell combo box."""
        return self.ui.comboBox_shell.currentData().value

    @Slot(str)
    def update_executable_tool_command(self, cmd: str):
        if cmd == self.tool._options.get("cmd") or (not cmd and self.tool._options.get("cmd") is None):
            return
        command_text = f"change executable tool command of {self.tool.name}"
        self.tool._toolbox.undo_stack.push(
            UpdateText(
                self.tool.name,
                cmd,
                self.tool._options["cmd"] if self.tool._options.get("cmd") else "",
                command_text,
                COMMAND_ID_UPDATE_COMMAND,
                self.tool.do_set_executable_tool_command.__name__,
                self._project,
            )
        )

    @Slot()
    def seal_executable_tool_command(self) -> None:
        """Seals update command for tools using an Executable Tool Specification."""
        self.tool._toolbox.undo_stack.push(SealCommand(COMMAND_ID_UPDATE_COMMAND))

    @Slot(int)
    def _update_shell(self, _row):
        """Updates shell."""
        self.tool.update_options({"shell": self.get_shell()})

    def set_widget_disabled_state(self, enabled):
        """Sets the enabled state for the Command line edit and the Shell combobox."""
        self.ui.comboBox_shell.setDisabled(enabled)
        self.ui.lineEdit_command.setDisabled(enabled)
