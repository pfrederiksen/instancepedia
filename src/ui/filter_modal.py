"""Filter modal for advanced instance filtering"""

from textual.app import ComposeResult
from textual.containers import Container, Vertical, VerticalScroll, Horizontal
from textual.widgets import Static, Input, Select, Button
from textual.screen import ModalScreen
from typing import Any

from src.services.filter_preset_service import FilterPresetService, FilterPreset


class FilterCriteria:
    """Container for filter criteria"""

    def __init__(self):
        self.min_vcpu: int | None = None
        self.max_vcpu: int | None = None
        self.min_memory_gb: float | None = None
        self.max_memory_gb: float | None = None
        self.gpu_filter: str = "any"  # any, yes, no
        self.current_generation: str = "any"  # any, yes, no
        self.burstable: str = "any"  # any, yes, no
        self.free_tier: str = "any"  # any, yes, no
        self.architecture: str = "any"  # any, x86_64, arm64
        self.processor_family: str = "any"  # any, intel, amd, graviton
        self.network_performance: str = "any"  # any, low, moderate, high, very_high
        self.family_filter: str = ""  # comma-separated list of families
        self.storage_type: str = "any"  # any, ebs_only, has_instance_store
        self.nvme_support: str = "any"  # any, required, supported, unsupported
        self.min_price: float | None = None  # minimum hourly price
        self.max_price: float | None = None  # maximum hourly price

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary"""
        return {
            "min_vcpu": self.min_vcpu,
            "max_vcpu": self.max_vcpu,
            "min_memory_gb": self.min_memory_gb,
            "max_memory_gb": self.max_memory_gb,
            "gpu_filter": self.gpu_filter,
            "current_generation": self.current_generation,
            "burstable": self.burstable,
            "free_tier": self.free_tier,
            "architecture": self.architecture,
            "processor_family": self.processor_family,
            "network_performance": self.network_performance,
            "family_filter": self.family_filter,
            "storage_type": self.storage_type,
            "nvme_support": self.nvme_support,
            "min_price": self.min_price,
            "max_price": self.max_price,
        }

    def from_dict(self, data: dict[str, Any]) -> None:
        """Load from dictionary"""
        self.min_vcpu = data.get("min_vcpu")
        self.max_vcpu = data.get("max_vcpu")
        self.min_memory_gb = data.get("min_memory_gb")
        self.max_memory_gb = data.get("max_memory_gb")
        self.gpu_filter = data.get("gpu_filter", "any")
        self.current_generation = data.get("current_generation", "any")
        self.burstable = data.get("burstable", "any")
        self.free_tier = data.get("free_tier", "any")
        self.architecture = data.get("architecture", "any")
        self.processor_family = data.get("processor_family", "any")
        self.network_performance = data.get("network_performance", "any")
        self.family_filter = data.get("family_filter", "")
        self.storage_type = data.get("storage_type", "any")
        self.nvme_support = data.get("nvme_support", "any")
        self.min_price = data.get("min_price")
        self.max_price = data.get("max_price")

    def has_active_filters(self) -> bool:
        """Check if any filters are active"""
        return (
            self.min_vcpu is not None
            or self.max_vcpu is not None
            or self.min_memory_gb is not None
            or self.max_memory_gb is not None
            or self.gpu_filter != "any"
            or self.current_generation != "any"
            or self.burstable != "any"
            or self.free_tier != "any"
            or self.architecture != "any"
            or self.processor_family != "any"
            or self.network_performance != "any"
            or bool(self.family_filter.strip())
            or self.storage_type != "any"
            or self.nvme_support != "any"
            or self.min_price is not None
            or self.max_price is not None
        )

    def reset(self) -> None:
        """Reset all filters to default"""
        self.__init__()


class FilterModal(ModalScreen):
    """Modal screen for setting instance filters"""

    BINDINGS = [
        ("escape", "cancel", "Cancel"),
    ]

    CSS = """
    FilterModal {
        align: center middle;
    }

    #filter-modal {
        layout: vertical;
        width: 96%;
        max-width: 120;
        height: 90%;
        overflow: hidden;
        border: thick $primary;
        background: $surface;
        padding: 1 2;
    }

    #filter-header {
        height: 1;
        text-align: center;
        text-style: bold;
        color: $primary;
        margin-bottom: 1;
    }

    #filter-content {
        height: 1fr;
        min-height: 1;
        scrollbar-gutter: stable;
        scrollbar-color: $accent;
        scrollbar-background: $panel;
        scrollbar-size-vertical: 1;
    }

    #filter-columns {
        height: auto;
        width: 100%;
    }

    #filter-left, #filter-right {
        width: 1fr;
        height: auto;
        padding: 0 1;
    }

    .filter-row, .preset-row {
        height: 3;
        width: 100%;
        margin: 0;
        align: left middle;
    }

    .filter-label {
        width: 14;
        margin-right: 1;
    }

    .filter-separator {
        width: 3;
        text-align: center;
        margin: 0 1;
    }

    Input {
        width: 1fr;
    }

    Select {
        width: 1fr;
    }

    #preset-select {
        width: 1fr;
    }

    #filter-footer {
        dock: bottom;
        height: auto;
        width: 100%;
        background: $surface;
    }

    #filter-buttons {
        height: 3;
        margin-top: 1;
        align: center middle;
    }

    Button {
        margin: 0 1;
    }

    #filter-help {
        height: 1;
        text-align: center;
        color: $text-muted;
    }
    """

    def __init__(self, current_criteria: FilterCriteria | None = None):
        super().__init__()
        self.criteria = current_criteria or FilterCriteria()
        self.preset_service = FilterPresetService()
        self._selected_preset_name: str | None = None

    def _get_preset_options(self) -> list[tuple[str, str]]:
        """Get list of preset options for the dropdown"""
        options = [("-- Select Preset --", "")]
        all_presets = self.preset_service.get_all_presets()
        for name, preset in sorted(all_presets.items()):
            # Mark custom presets with asterisk
            if self.preset_service.is_custom_preset(name):
                label = f"* {name}"
            else:
                label = name
            if preset.description:
                label = f"{label} ({preset.description[:30]}...)" if len(preset.description) > 30 else f"{label} ({preset.description})"
            options.append((label, name))
        return options

    def compose(self) -> ComposeResult:
        with Container(id="filter-modal"):
            yield Static("Filter Instances", id="filter-header")

            with VerticalScroll(id="filter-content"):
                with Horizontal(id="filter-columns"):
                    with Vertical(id="filter-left"):
                        yield from self._left_fields()
                    with Vertical(id="filter-right"):
                        yield from self._right_fields()

            with Vertical(id="filter-footer"):
                with Horizontal(id="filter-buttons"):
                    yield Button("Apply", variant="primary", id="apply-button")
                    yield Button("Save", id="save-preset-button")
                    yield Button("Reset", id="reset-button")
                    yield Button("Cancel", id="cancel-button")
                yield Static("Esc: Cancel    * = custom preset", id="filter-help")

    def _row(self, label: str, *controls: Static | Input | Select, preset: bool = False) -> ComposeResult:
        with Horizontal(classes="preset-row" if preset else "filter-row"):
            yield Static(label, classes="filter-label")
            yield from controls

    def _num(self, placeholder: str, value: int | float | None, widget_id: str) -> Input:
        return Input(
            placeholder=placeholder,
            value="" if value is None else str(value),
            id=widget_id,
        )

    def _choice(self, options: list[tuple[str, str]], value: str, widget_id: str) -> Select:
        return Select(options, value=value, id=widget_id)

    def _left_fields(self) -> ComposeResult:
        yes_no = [("Any", "any"), ("Yes", "yes"), ("No", "no")]
        yield from self._row(
            "Preset",
            Select(self._get_preset_options(), value="", id="preset-select", allow_blank=True),
            preset=True,
        )
        yield from self._row(
            "vCPU",
            self._num("Min", self.criteria.min_vcpu, "min-vcpu"),
            Static("-", classes="filter-separator"),
            self._num("Max", self.criteria.max_vcpu, "max-vcpu"),
        )
        yield from self._row(
            "Memory GB",
            self._num("Min", self.criteria.min_memory_gb, "min-memory"),
            Static("-", classes="filter-separator"),
            self._num("Max", self.criteria.max_memory_gb, "max-memory"),
        )
        yield from self._row("GPU", self._choice(yes_no, self.criteria.gpu_filter, "gpu-filter"))
        yield from self._row(
            "Current gen",
            self._choice(yes_no, self.criteria.current_generation, "current-gen-filter"),
        )
        yield from self._row(
            "Burstable",
            self._choice(yes_no, self.criteria.burstable, "burstable-filter"),
        )
        yield from self._row(
            "Free tier",
            self._choice(yes_no, self.criteria.free_tier, "free-tier-filter"),
        )

    def _right_fields(self) -> ComposeResult:
        yield from self._row(
            "Architecture",
            self._choice(
                [("Any", "any"), ("x86_64", "x86_64"), ("ARM64", "arm64")],
                self.criteria.architecture,
                "arch-filter",
            ),
        )
        yield from self._row(
            "Processor",
            self._choice(
                [("Any", "any"), ("Intel", "intel"), ("AMD", "amd"), ("Graviton", "graviton")],
                self.criteria.processor_family,
                "processor-family-filter",
            ),
        )
        yield from self._row(
            "Network",
            self._choice(
                [
                    ("Any", "any"),
                    ("Low", "low"),
                    ("Moderate", "moderate"),
                    ("High", "high"),
                    ("Very High", "very_high"),
                ],
                self.criteria.network_performance,
                "network-performance-filter",
            ),
        )
        yield from self._row(
            "Families",
            Input(placeholder="t3, m5, c6i", value=self.criteria.family_filter, id="family-filter"),
        )
        yield from self._row(
            "Storage",
            self._choice(
                [("Any", "any"), ("EBS Only", "ebs_only"), ("Instance Store", "has_instance_store")],
                self.criteria.storage_type,
                "storage-type-filter",
            ),
        )
        yield from self._row(
            "NVMe",
            self._choice(
                [
                    ("Any", "any"),
                    ("Required", "required"),
                    ("Supported", "supported"),
                    ("Unsupported", "unsupported"),
                ],
                self.criteria.nvme_support,
                "nvme-filter",
            ),
        )
        yield from self._row(
            "Price $/hr",
            self._num("Min", self.criteria.min_price, "min-price"),
            Static("-", classes="filter-separator"),
            self._num("Max", self.criteria.max_price, "max-price"),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle button presses"""
        if event.button.id == "apply-button":
            self._apply_filters()
        elif event.button.id == "save-preset-button":
            self._show_save_preset_dialog()
        elif event.button.id == "reset-button":
            self._reset_filters()
        elif event.button.id == "cancel-button":
            self.dismiss(None)

    def on_select_changed(self, event: Select.Changed) -> None:
        """Handle preset selection"""
        if event.select.id == "preset-select" and event.value:
            self._apply_preset(event.value)

    def _apply_preset(self, preset_name: str) -> None:
        """Apply a preset to the filter fields"""
        preset = self.preset_service.get_preset(preset_name)
        if not preset:
            return

        self._selected_preset_name = preset_name

        # Convert preset to filter criteria and populate fields
        criteria = preset.to_filter_criteria()

        # Update all the input fields
        self.query_one("#min-vcpu", Input).value = str(criteria.min_vcpu) if criteria.min_vcpu is not None else ""
        self.query_one("#max-vcpu", Input).value = str(criteria.max_vcpu) if criteria.max_vcpu is not None else ""
        self.query_one("#min-memory", Input).value = str(criteria.min_memory_gb) if criteria.min_memory_gb is not None else ""
        self.query_one("#max-memory", Input).value = str(criteria.max_memory_gb) if criteria.max_memory_gb is not None else ""
        self.query_one("#gpu-filter", Select).value = criteria.gpu_filter
        self.query_one("#current-gen-filter", Select).value = criteria.current_generation
        self.query_one("#burstable-filter", Select).value = criteria.burstable
        self.query_one("#free-tier-filter", Select).value = criteria.free_tier
        self.query_one("#arch-filter", Select).value = criteria.architecture
        self.query_one("#processor-family-filter", Select).value = criteria.processor_family
        self.query_one("#network-performance-filter", Select).value = criteria.network_performance
        self.query_one("#family-filter", Input).value = criteria.family_filter
        self.query_one("#storage-type-filter", Select).value = criteria.storage_type
        self.query_one("#nvme-filter", Select).value = criteria.nvme_support
        self.query_one("#min-price", Input).value = str(criteria.min_price) if criteria.min_price is not None else ""
        self.query_one("#max-price", Input).value = str(criteria.max_price) if criteria.max_price is not None else ""

    def _show_save_preset_dialog(self) -> None:
        """Show dialog to save current filters as a preset"""
        # Collect current criteria first
        criteria = self._collect_criteria()

        # Check if there are any active filters
        if not criteria.has_active_filters():
            self.notify("No filters to save. Set at least one filter first.", severity="warning")
            return

        # Push the save preset modal
        from src.ui.save_preset_modal import SavePresetModal
        self.app.push_screen(
            SavePresetModal(criteria, self._selected_preset_name),
            self._on_save_preset_complete
        )

    def _on_save_preset_complete(self, result: FilterPreset | None) -> None:
        """Handle save preset modal result"""
        if result:
            # Refresh the preset dropdown
            preset_select = self.query_one("#preset-select", Select)
            preset_select.set_options(self._get_preset_options())
            preset_select.value = result.name
            self._selected_preset_name = result.name
            self.notify(f"Preset '{result.name}' saved successfully!", severity="information")

    def _collect_criteria(self) -> FilterCriteria:
        """Collect current filter values into FilterCriteria"""
        criteria = FilterCriteria()

        # Get vCPU values
        min_vcpu_input = self.query_one("#min-vcpu", Input)
        max_vcpu_input = self.query_one("#max-vcpu", Input)
        try:
            if min_vcpu_input.value.strip():
                criteria.min_vcpu = int(min_vcpu_input.value.strip())
        except ValueError:
            pass
        try:
            if max_vcpu_input.value.strip():
                criteria.max_vcpu = int(max_vcpu_input.value.strip())
        except ValueError:
            pass

        # Get memory values
        min_memory_input = self.query_one("#min-memory", Input)
        max_memory_input = self.query_one("#max-memory", Input)
        try:
            if min_memory_input.value.strip():
                criteria.min_memory_gb = float(min_memory_input.value.strip())
        except ValueError:
            pass
        try:
            if max_memory_input.value.strip():
                criteria.max_memory_gb = float(max_memory_input.value.strip())
        except ValueError:
            pass

        # Get select values
        criteria.gpu_filter = self.query_one("#gpu-filter", Select).value
        criteria.current_generation = self.query_one("#current-gen-filter", Select).value
        criteria.burstable = self.query_one("#burstable-filter", Select).value
        criteria.free_tier = self.query_one("#free-tier-filter", Select).value
        criteria.architecture = self.query_one("#arch-filter", Select).value
        criteria.processor_family = self.query_one("#processor-family-filter", Select).value
        criteria.network_performance = self.query_one("#network-performance-filter", Select).value
        criteria.storage_type = self.query_one("#storage-type-filter", Select).value
        criteria.nvme_support = self.query_one("#nvme-filter", Select).value

        # Get family filter
        criteria.family_filter = self.query_one("#family-filter", Input).value.strip()

        # Get price range values
        min_price_input = self.query_one("#min-price", Input)
        max_price_input = self.query_one("#max-price", Input)
        try:
            if min_price_input.value.strip():
                criteria.min_price = float(min_price_input.value.strip())
        except ValueError:
            pass
        try:
            if max_price_input.value.strip():
                criteria.max_price = float(max_price_input.value.strip())
        except ValueError:
            pass

        return criteria

    def _apply_filters(self) -> None:
        """Collect filter values and apply"""
        criteria = self._collect_criteria()
        # Dismiss with criteria
        self.dismiss(criteria)

    def _reset_filters(self) -> None:
        """Reset all filter inputs to default"""
        self.query_one("#preset-select", Select).value = ""
        self._selected_preset_name = None
        self.query_one("#min-vcpu", Input).value = ""
        self.query_one("#max-vcpu", Input).value = ""
        self.query_one("#min-memory", Input).value = ""
        self.query_one("#max-memory", Input).value = ""
        self.query_one("#gpu-filter", Select).value = "any"
        self.query_one("#current-gen-filter", Select).value = "any"
        self.query_one("#burstable-filter", Select).value = "any"
        self.query_one("#free-tier-filter", Select).value = "any"
        self.query_one("#arch-filter", Select).value = "any"
        self.query_one("#processor-family-filter", Select).value = "any"
        self.query_one("#network-performance-filter", Select).value = "any"
        self.query_one("#family-filter", Input).value = ""
        self.query_one("#storage-type-filter", Select).value = "any"
        self.query_one("#nvme-filter", Select).value = "any"
        self.query_one("#min-price", Input).value = ""
        self.query_one("#max-price", Input).value = ""

    def action_cancel(self) -> None:
        """Cancel and close modal"""
        self.dismiss(None)
