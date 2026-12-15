"""Instance type detail screen"""

import asyncio
from textual.app import ComposeResult
from textual.containers import Container, Vertical, ScrollableContainer
from textual.widgets import Static, Label
from textual.screen import Screen
from textual import events

from src.models.instance_type import InstanceType
from src.services.free_tier_service import FreeTierService
from src.services.async_aws_client import AsyncAWSClient
from src.services.async_pricing_service import AsyncPricingService
from src.services.ebs_recommendation_service import EbsRecommendationService
from src.services.pricing_service import PricingService
from src.services.aws_client import AWSClient
from src.debug import DebugLog, DebugPane
from src.ui.pricing_history_modal import PricingHistoryModal
from src.ui.optimization_modal import OptimizationModal
from src.ui.region_selector_modal import RegionSelectorModal
from src.ui.region_comparison_modal import RegionComparisonModal


class InstanceDetail(Screen):
    """Screen for displaying instance type details"""

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("escape", "back", "Back"),
        ("p", "show_pricing_history", "Price History"),
        ("o", "show_optimization", "Optimize"),
        ("r", "show_region_comparison", "Compare Regions"),
    ]

    def __init__(self, instance_type: InstanceType):
        super().__init__()
        DebugLog.log(f"InstanceDetail.__init__() called for: {instance_type.instance_type}")
        self.instance_type = instance_type
        self.free_tier_service = FreeTierService()
        self.ebs_recommendation_service = EbsRecommendationService()
        self._pricing_worker = None
        self._async_client = None  # Store reference for cleanup on unmount

    def compose(self) -> ComposeResult:
        DebugLog.log("InstanceDetail.compose() called")
        with Vertical():
            with Container(id="detail-container"):
                yield Static(self.instance_type.instance_type, id="header")
                yield Static("", id="detail-summary")
                with ScrollableContainer(id="detail-content"):
                    yield Static("Loading...", id="detail-text")  # Show something immediately
                yield Static(
                    "P: Price History | O: Optimize | R: Compare Regions | Esc: Back | Q: Quit",
                    id="help-text"
                )
            if DebugLog.is_enabled():
                yield DebugPane()
        DebugLog.log("InstanceDetail.compose() completed")

    def on_mount(self) -> None:
        """Render detail content when screen is mounted"""
        DebugLog.log("InstanceDetail.on_mount() called")
        # Force immediate refresh to show the screen
        self.refresh()
        # Use set_timer to render details after a brief delay to ensure widgets are ready
        self.set_timer(0.2, self._render_details)
        # Fetch spot price and savings plans if not already loaded
        self._fetch_pricing_if_needed()

    def _render_compute_section(self, inst: InstanceType, lines: list) -> None:
        """Render compute resources section (CPU, Memory, GPU)

        Args:
            inst: The instance type to render
            lines: List to append formatted lines to
        """
        # Compute
        lines.append("Compute")
        lines.append(f"  • vCPU:              {inst.vcpu_info.default_vcpus}")
        if inst.vcpu_info.default_cores:
            lines.append(f"  • Default Cores:     {inst.vcpu_info.default_cores}")
        if inst.vcpu_info.default_threads_per_core:
            lines.append(f"  • Threads per Core:  {inst.vcpu_info.default_threads_per_core}")
        if inst.processor_info.sustained_clock_speed_in_ghz:
            lines.append(f"  • Sustained Clock:   {inst.processor_info.sustained_clock_speed_in_ghz} GHz")
        lines.append("")

        # Memory
        lines.append("Memory")
        memory_gb = inst.memory_info.size_in_gb
        lines.append(f"  • Total Memory:      {memory_gb:.2f} GB ({inst.memory_info.size_in_mib} MiB)")
        lines.append("")

        # GPU/Accelerators
        if inst.gpu_info:
            lines.append("GPU/Accelerators")

            # Check if this is a fractional/shared GPU instance
            if inst.gpu_info.is_fractional_gpu:
                lines.append(f"  • Type:              Shared/Fractional GPU")
                for gpu_device in inst.gpu_info.gpus:
                    gpu_name = f"{gpu_device.manufacturer} {gpu_device.name}"
                    lines.append(f"  • GPU:               {gpu_name}")
                    if gpu_device.memory_in_gb:
                        lines.append(f"  • GPU Memory:        {gpu_device.memory_in_gb:.1f} GB")
                lines.append(f"  • Note:              Fractional GPU allocation (e.g., g6f instances)")
            else:
                lines.append(f"  • Total GPUs:        {inst.gpu_info.total_gpu_count}")

                # Show details for each GPU device type
                for gpu_device in inst.gpu_info.gpus:
                    gpu_name = f"{gpu_device.manufacturer} {gpu_device.name}"
                    lines.append(f"  • {gpu_name}:")
                    lines.append(f"      Count:           {gpu_device.count}")
                    if gpu_device.memory_in_gb:
                        lines.append(f"      Memory per GPU:  {gpu_device.memory_in_gb:.0f} GB")

                # Total GPU memory if available
                if inst.gpu_info.total_gpu_memory_in_gb:
                    lines.append(f"  • Total GPU Memory:  {inst.gpu_info.total_gpu_memory_in_gb:.0f} GB")
            lines.append("")

    def _render_network_section(self, inst: InstanceType, lines: list) -> None:
        """Render network section

        Args:
            inst: The instance type to render
            lines: List to append formatted lines to
        """
        lines.append("Network")
        lines.append(f"  • Performance:       {inst.network_info.network_performance}")
        if inst.network_info.baseline_bandwidth_in_gbps or inst.network_info.peak_bandwidth_in_gbps:
            bandwidth_display = inst.network_info.format_bandwidth()
            lines.append(f"  • Bandwidth:         {bandwidth_display}")
        lines.append(f"  • Max Interfaces:    {inst.network_info.maximum_network_interfaces}")
        lines.append(f"  • Max IPv4 per ENI:  {inst.network_info.maximum_ipv4_addresses_per_interface}")
        lines.append(f"  • Max IPv6 per ENI:  {inst.network_info.maximum_ipv6_addresses_per_interface}")
        lines.append("")

    def _render_storage_section(self, inst: InstanceType, lines: list) -> None:
        """Render storage, EBS recommendations, architecture, and additional info sections

        Args:
            inst: The instance type to render
            lines: List to append formatted lines to
        """
        # Storage
        lines.append("Storage")
        lines.append(f"  • EBS Optimized:     {inst.ebs_info.ebs_optimized_support.title()}")
        if inst.ebs_info.ebs_optimized_info:
            ebs_info = inst.ebs_info.ebs_optimized_info
            if "MaximumBandwidthMbps" in ebs_info:
                lines.append(f"  • EBS Bandwidth:     Up to {ebs_info['MaximumBandwidthMbps']} Mbps")
            if "MaximumThroughputMBps" in ebs_info:
                lines.append(f"  • EBS Throughput:    Up to {ebs_info['MaximumThroughputMBps']} MB/s")
        if inst.instance_storage_info:
            if inst.instance_storage_info.total_size_in_gb:
                lines.append(f"  • Instance Storage:  {inst.instance_storage_info.total_size_in_gb} GB")
            if inst.instance_storage_info.nvme_support:
                lines.append(f"  • NVMe Support:      {inst.instance_storage_info.nvme_support}")
        else:
            lines.append("  • Instance Storage:  Not Available")
        lines.append("")

        # EBS Recommendations
        if inst.ebs_info.ebs_optimized_support in ["default", "supported"]:
            lines.append("Recommended EBS Volume Types")
            recommendations = self.ebs_recommendation_service.get_recommendations(
                inst.ebs_info.ebs_optimized_support,
                inst.ebs_info.ebs_optimized_info
            )
            for i, rec in enumerate(recommendations[:3], 1):
                lines.append(f"  {i}. {rec.volume_type.upper()} - {rec.description}")
                if rec.iops_range:
                    lines.append(f"     IOPS: {rec.iops_range}")
                if rec.throughput_range:
                    lines.append(f"     Throughput: {rec.throughput_range}")
            lines.append("")

        # Architecture & Virtualization
        lines.append("Architecture & Virtualization")
        arch_str = ", ".join(inst.processor_info.supported_architectures)
        lines.append(f"  • Supported Architectures:  {arch_str}")
        lines.append("")

        # Additional Info
        lines.append("Additional Info")
        lines.append(f"  • Generation:                {inst.generation_label}")
        lines.append(f"  • Burstable Performance:     {'Yes' if inst.burstable_performance_supported else 'No'}")
        lines.append(f"  • Current Generation:        {'Yes' if inst.current_generation else 'No'}")
        lines.append(f"  • Hibernation Supported:      {'Yes' if inst.hibernation_supported else 'No'}")
        lines.append("")

    def _render_pricing_section(self, inst: InstanceType, lines: list) -> None:
        """Render pricing section (on-demand, spot, savings plans, reserved instances)

        Args:
            inst: The instance type to render
            lines: List to append formatted lines to
        """
        # Pricing section
        lines.append("━" * 60)
        lines.append("")
        lines.append("Pricing")
        lines.append("")

        if inst.pricing:
            if inst.pricing.on_demand_price:
                lines.append(f"  • On-Demand Price:        ${inst.pricing.on_demand_price:.4f} per hour")

                # Cost calculator
                monthly_cost = inst.pricing.calculate_monthly_cost()
                annual_cost = inst.pricing.calculate_annual_cost()

                if monthly_cost:
                    lines.append(f"  • Monthly Cost (730 hrs): ${monthly_cost:.2f}")
                if annual_cost:
                    lines.append(f"  • Annual Cost (8,760 hrs): ${annual_cost:.2f}")

                # Cost per vCPU and per GB RAM
                cost_per_vcpu = inst.pricing.on_demand_price / inst.vcpu_info.default_vcpus if inst.vcpu_info.default_vcpus > 0 else None
                cost_per_gb = inst.pricing.on_demand_price / inst.memory_info.size_in_gb if inst.memory_info.size_in_gb > 0 else None

                if cost_per_vcpu:
                    lines.append(f"  • Cost per vCPU/hour:     ${cost_per_vcpu:.6f}")
                if cost_per_gb:
                    lines.append(f"  • Cost per GB RAM/hour:   ${cost_per_gb:.6f}")
            else:
                lines.append("  • On-Demand Price:        Not available")

            if inst.pricing.spot_price:
                lines.append(f"  • Current Spot Price:     ${inst.pricing.spot_price:.4f} per hour")
                if inst.pricing.on_demand_price:
                    savings = ((inst.pricing.on_demand_price - inst.pricing.spot_price) / inst.pricing.on_demand_price) * 100
                    lines.append(f"  • Spot Savings:           {savings:.1f}% off on-demand")
            elif inst.pricing and inst.pricing.on_demand_price:
                # Spot price is being fetched
                lines.append("  • Current Spot Price:     Loading...")
            else:
                lines.append("  • Current Spot Price:     Not available")
                # Provide helpful suggestions when spot is unavailable
                is_metal = inst.instance_type and ".metal" in inst.instance_type
                is_mac = inst.instance_type and inst.instance_type.startswith("mac")
                if is_metal or is_mac:
                    lines.append("    (Spot not supported for this instance type)")
                else:
                    lines.append("    (Try a different region or use Savings Plans)")

            # Spot price history (7-day trends)
            if inst.pricing and inst.pricing.spot_price:
                lines.append("")
                lines.append("  Spot Price Trends (7 days):")

                # Fetch spot price history synchronously
                # Note: This is done synchronously to keep the UI simple, but could be async
                try:
                    from src.config.settings import Settings
                    settings = Settings()
                    region = settings.aws_region

                    # Get the region from the app's context if available
                    # For now, we'll show a simplified message
                    lines.append("    (Fetch spot history via CLI: instancepedia spot-history " + inst.instance_type + ")")
                except Exception:
                    pass

            # Savings Plans pricing
            lines.append("")
            if inst.pricing.savings_plan_1yr_no_upfront:
                lines.append(f"  • 1-Year Savings Plan:    ${inst.pricing.savings_plan_1yr_no_upfront:.4f} per hour")
                savings_1yr = inst.pricing.calculate_savings_percentage("1yr")
                if savings_1yr:
                    lines.append(f"  • 1-Year Savings:         {savings_1yr:.1f}% off on-demand")
            else:
                lines.append("  • 1-Year Savings Plan:    Not available")

            if inst.pricing.savings_plan_3yr_no_upfront:
                lines.append(f"  • 3-Year Savings Plan:    ${inst.pricing.savings_plan_3yr_no_upfront:.4f} per hour")
                savings_3yr = inst.pricing.calculate_savings_percentage("3yr")
                if savings_3yr:
                    lines.append(f"  • 3-Year Savings:         {savings_3yr:.1f}% off on-demand")
            else:
                lines.append("  • 3-Year Savings Plan:    Not available")

            # Reserved Instances (Standard, 1-Year)
            lines.append("")
            lines.append("  Reserved Instances (Standard, 1-Year):")
            if inst.pricing.ri_1yr_no_upfront:
                savings_ri = inst.pricing.calculate_savings_percentage("ri_1yr_no_upfront")
                savings_str = f" ({savings_ri:.1f}% savings)" if savings_ri else ""
                lines.append(f"  • No Upfront:             ${inst.pricing.ri_1yr_no_upfront:.4f} per hour{savings_str}")
            else:
                lines.append("  • No Upfront:             Not available")

            if inst.pricing.ri_1yr_partial_upfront:
                savings_ri = inst.pricing.calculate_savings_percentage("ri_1yr_partial_upfront")
                savings_str = f" ({savings_ri:.1f}% savings)" if savings_ri else ""
                lines.append(f"  • Partial Upfront:        ${inst.pricing.ri_1yr_partial_upfront:.4f} per hour{savings_str} *")
            else:
                lines.append("  • Partial Upfront:        Not available")

            if inst.pricing.ri_1yr_all_upfront:
                savings_ri = inst.pricing.calculate_savings_percentage("ri_1yr_all_upfront")
                savings_str = f" ({savings_ri:.1f}% savings)" if savings_ri else ""
                lines.append(f"  • All Upfront:            ${inst.pricing.ri_1yr_all_upfront:.4f} per hour{savings_str} *")
            else:
                lines.append("  • All Upfront:            Not available")

            # Reserved Instances (Standard, 3-Year)
            lines.append("")
            lines.append("  Reserved Instances (Standard, 3-Year):")
            if inst.pricing.ri_3yr_no_upfront:
                savings_ri = inst.pricing.calculate_savings_percentage("ri_3yr_no_upfront")
                savings_str = f" ({savings_ri:.1f}% savings)" if savings_ri else ""
                lines.append(f"  • No Upfront:             ${inst.pricing.ri_3yr_no_upfront:.4f} per hour{savings_str}")
            else:
                lines.append("  • No Upfront:             Not available")

            if inst.pricing.ri_3yr_partial_upfront:
                savings_ri = inst.pricing.calculate_savings_percentage("ri_3yr_partial_upfront")
                savings_str = f" ({savings_ri:.1f}% savings)" if savings_ri else ""
                lines.append(f"  • Partial Upfront:        ${inst.pricing.ri_3yr_partial_upfront:.4f} per hour{savings_str} *")
            else:
                lines.append("  • Partial Upfront:        Not available")

            if inst.pricing.ri_3yr_all_upfront:
                savings_ri = inst.pricing.calculate_savings_percentage("ri_3yr_all_upfront")
                savings_str = f" ({savings_ri:.1f}% savings)" if savings_ri else ""
                lines.append(f"  • All Upfront:            ${inst.pricing.ri_3yr_all_upfront:.4f} per hour{savings_str} *")
            else:
                lines.append("  • All Upfront:            Not available")

            # Add note about effective hourly rates
            lines.append("")
            lines.append("  * Effective hourly rate (includes prorated upfront payment)")
        else:
            lines.append("  • Pricing information:     Not loaded")
            lines.append("  • (Pricing is fetched in the background)")

    def _render_details(self) -> None:
        """Render the detailed information"""
        DebugLog.log("InstanceDetail._render_details() called")
        try:
            inst = self.instance_type
            DebugLog.log(f"Rendering details for: {inst.instance_type}")
            is_free_tier = self.free_tier_service.is_eligible(inst.instance_type)
            free_tier_info = self.free_tier_service.get_info()

            summary = self.query_one("#detail-summary", Static)
            memory_gb = inst.memory_info.size_in_gb
            memory = f"{memory_gb:.2f} GB" if memory_gb < 1 else f"{memory_gb:.1f} GB"
            bits = [
                f"{inst.vcpu_info.default_vcpus} vCPU",
                memory,
            ]
            if inst.pricing and inst.pricing.on_demand_price is not None:
                bits.append(f"${inst.pricing.on_demand_price:.4f}/hr")
            if is_free_tier:
                bits.append("free tier")
            summary.update("   ".join(bits))

            lines = []
            lines.append(inst.instance_type)
            lines.append("")

            # Free tier section
            if is_free_tier:
                lines.append("━" * 60)
                lines.append("")
                lines.append("🆓 AWS FREE TIER ELIGIBLE")
                lines.append(f"  • {free_tier_info['hours_per_month']} hours/month for {free_tier_info['duration_months']} months (new accounts)")
                lines.append("  • Available in most regions")
                lines.append(f"  • Includes {', '.join(free_tier_info['instance_types'])}")
                lines.append("")
                lines.append("━" * 60)
                lines.append("")

            # Render sections using extracted helper methods
            self._render_compute_section(inst, lines)
            self._render_network_section(inst, lines)
            self._render_storage_section(inst, lines)
            self._render_pricing_section(inst, lines)

            detail_text = self.query_one("#detail-text", Static)
            detail_text.update("\n".join(lines))
            DebugLog.log("InstanceDetail content rendered successfully")
            # Force refresh to ensure content is visible
            self.refresh()
        except Exception as e:
            DebugLog.log(f"ERROR rendering details: {e}")
            import traceback
            import logging
            DebugLog.log(f"Traceback: {traceback.format_exc()}")
            logger = logging.getLogger("instancepedia")
            logger.error(f"Failed to render instance details: {e}", exc_info=True)
            # Try to show error message
            try:
                detail_text = self.query_one("#detail-text", Static)
                detail_text.update(f"Error loading details: {str(e)}")
            except Exception as inner_e:
                # Widget may not exist yet or screen may be transitioning
                logger.debug(f"Failed to update error message in detail text widget: {inner_e}")

    def _fetch_pricing_if_needed(self) -> None:
        """Fetch spot price, savings plans, and reserved instances for this instance if not already loaded"""
        inst = self.instance_type

        # Check what pricing data we need to fetch
        needs_spot = inst.pricing and inst.pricing.on_demand_price is not None and inst.pricing.spot_price is None
        needs_savings_1yr = inst.pricing and inst.pricing.on_demand_price is not None and inst.pricing.savings_plan_1yr_no_upfront is None
        needs_savings_3yr = inst.pricing and inst.pricing.on_demand_price is not None and inst.pricing.savings_plan_3yr_no_upfront is None

        # Check for RI pricing
        needs_ri_1yr_no = inst.pricing and inst.pricing.on_demand_price is not None and inst.pricing.ri_1yr_no_upfront is None
        needs_ri_1yr_partial = inst.pricing and inst.pricing.on_demand_price is not None and inst.pricing.ri_1yr_partial_upfront is None
        needs_ri_1yr_all = inst.pricing and inst.pricing.on_demand_price is not None and inst.pricing.ri_1yr_all_upfront is None
        needs_ri_3yr_no = inst.pricing and inst.pricing.on_demand_price is not None and inst.pricing.ri_3yr_no_upfront is None
        needs_ri_3yr_partial = inst.pricing and inst.pricing.on_demand_price is not None and inst.pricing.ri_3yr_partial_upfront is None
        needs_ri_3yr_all = inst.pricing and inst.pricing.on_demand_price is not None and inst.pricing.ri_3yr_all_upfront is None

        if (needs_spot or needs_savings_1yr or needs_savings_3yr or
            needs_ri_1yr_no or needs_ri_1yr_partial or needs_ri_1yr_all or
            needs_ri_3yr_no or needs_ri_3yr_partial or needs_ri_3yr_all):

            async def fetch_pricing():
                """Async worker to fetch spot price, savings plans, and RI pricing"""
                try:
                    # Get region and settings from app
                    if hasattr(self.app, 'current_region') and self.app.current_region:
                        region = self.app.current_region
                        settings = self.app.settings if hasattr(self.app, 'settings') else None

                        DebugLog.log(f"Fetching additional pricing for {inst.instance_type} in {region}")

                        # Create client and store reference for cleanup on unmount
                        self._async_client = AsyncAWSClient(
                            region,
                            settings.aws_profile if settings else None,
                            connect_timeout=settings.aws_connect_timeout if settings else 10,
                            read_timeout=settings.aws_read_timeout if settings else 60,
                            pricing_timeout=settings.pricing_read_timeout if settings else 90,
                            max_pool_connections=settings.max_pool_connections if settings else 50
                        )

                        # Use async with for proper resource management
                        async with self._async_client as async_client:
                            pricing_service = AsyncPricingService(async_client, settings=settings)

                            # Fetch spot price if needed
                            if needs_spot:
                                spot_price = await pricing_service.get_spot_price(inst.instance_type, region)
                                if inst.pricing:
                                    inst.pricing.spot_price = spot_price
                                DebugLog.log(f"Spot price for {inst.instance_type}: {spot_price}")

                            # Fetch 1-year savings plan if needed
                            if needs_savings_1yr:
                                savings_1yr = await pricing_service.get_savings_plan_price(inst.instance_type, region, "1yr")
                                if inst.pricing:
                                    inst.pricing.savings_plan_1yr_no_upfront = savings_1yr
                                DebugLog.log(f"1-year savings plan for {inst.instance_type}: {savings_1yr}")

                            # Fetch 3-year savings plan if needed
                            if needs_savings_3yr:
                                savings_3yr = await pricing_service.get_savings_plan_price(inst.instance_type, region, "3yr")
                                if inst.pricing:
                                    inst.pricing.savings_plan_3yr_no_upfront = savings_3yr
                                DebugLog.log(f"3-year savings plan for {inst.instance_type}: {savings_3yr}")

                            # Fetch RI pricing if needed
                            if needs_ri_1yr_no:
                                ri_price = await pricing_service.get_reserved_instance_price(inst.instance_type, region, "1yr", "no_upfront")
                                if inst.pricing:
                                    inst.pricing.ri_1yr_no_upfront = ri_price
                                DebugLog.log(f"1-year RI (no upfront) for {inst.instance_type}: {ri_price}")

                            if needs_ri_1yr_partial:
                                ri_price = await pricing_service.get_reserved_instance_price(inst.instance_type, region, "1yr", "partial_upfront")
                                if inst.pricing:
                                    inst.pricing.ri_1yr_partial_upfront = ri_price
                                DebugLog.log(f"1-year RI (partial upfront) for {inst.instance_type}: {ri_price}")

                            if needs_ri_1yr_all:
                                ri_price = await pricing_service.get_reserved_instance_price(inst.instance_type, region, "1yr", "all_upfront")
                                if inst.pricing:
                                    inst.pricing.ri_1yr_all_upfront = ri_price
                                DebugLog.log(f"1-year RI (all upfront) for {inst.instance_type}: {ri_price}")

                            if needs_ri_3yr_no:
                                ri_price = await pricing_service.get_reserved_instance_price(inst.instance_type, region, "3yr", "no_upfront")
                                if inst.pricing:
                                    inst.pricing.ri_3yr_no_upfront = ri_price
                                DebugLog.log(f"3-year RI (no upfront) for {inst.instance_type}: {ri_price}")

                            if needs_ri_3yr_partial:
                                ri_price = await pricing_service.get_reserved_instance_price(inst.instance_type, region, "3yr", "partial_upfront")
                                if inst.pricing:
                                    inst.pricing.ri_3yr_partial_upfront = ri_price
                                DebugLog.log(f"3-year RI (partial upfront) for {inst.instance_type}: {ri_price}")

                            if needs_ri_3yr_all:
                                ri_price = await pricing_service.get_reserved_instance_price(inst.instance_type, region, "3yr", "all_upfront")
                                if inst.pricing:
                                    inst.pricing.ri_3yr_all_upfront = ri_price
                                DebugLog.log(f"3-year RI (all upfront) for {inst.instance_type}: {ri_price}")

                            # Update the UI (we're already on the main thread in async context)
                            try:
                                self._render_details()
                            except Exception as e:
                                DebugLog.log(f"Error updating UI after pricing fetch: {e}")

                        # async with will handle cleanup automatically via __aexit__
                        DebugLog.log("Async client context exited, cleanup should be complete")

                    else:
                        DebugLog.log("Cannot fetch pricing: region not set")
                except asyncio.CancelledError:
                    DebugLog.log(f"Pricing fetch cancelled for {inst.instance_type}")
                    # Re-raise to let the worker handle it
                    raise
                except Exception as e:
                    DebugLog.log(f"Error fetching pricing for {inst.instance_type}: {e}")

            # Run async fetch as a worker and store reference
            self._pricing_worker = self.app.run_worker(fetch_pricing, exit_on_error=False)

    def on_unmount(self) -> None:
        """Cleanup when screen is unmounted"""
        # Cancel pricing worker if still running
        if self._pricing_worker is not None and not self._pricing_worker.is_finished:
            try:
                self._pricing_worker.cancel()
                DebugLog.log("Cancelled pricing worker on screen unmount")
            except Exception as e:
                DebugLog.log(f"Error cancelling pricing worker: {e}")

        # Do synchronous cleanup of the async client to prevent unclosed warnings
        # This is necessary because the worker cancellation may not complete cleanup
        if self._async_client is not None:
            try:
                self._close_async_client_sync()
                DebugLog.log("Closed async client synchronously on unmount")
            except Exception as e:
                DebugLog.log(f"Error closing async client on unmount: {e}")

    def _close_async_client_sync(self) -> None:
        """Synchronously close the async client's underlying connections."""
        if self._async_client is None:
            return

        client = self._async_client
        self._async_client = None

        # Close each boto client's underlying aiohttp session
        for boto_client in [client._ec2_client, client._pricing_client]:
            if boto_client is not None:
                try:
                    if hasattr(boto_client, '_endpoint'):
                        endpoint = boto_client._endpoint
                        http_session = getattr(endpoint, 'http_session', None)
                        if http_session is not None:
                            # Close the connector
                            connector = getattr(http_session, '_connector', None) or getattr(http_session, 'connector', None)
                            if connector is not None and not getattr(connector, 'closed', True):
                                connector.close()
                            # Mark session as closed to prevent __del__ warning
                            if hasattr(http_session, '_closed'):
                                http_session._closed = True
                except Exception:
                    pass  # Best effort cleanup

    def action_show_pricing_history(self) -> None:
        """Show spot price history modal"""
        # Get region from app
        region = getattr(self.app, 'current_region', 'us-east-1')
        profile = getattr(self.app, 'settings', None)
        profile = profile.aws_profile if profile else None

        # Open pricing history modal
        modal = PricingHistoryModal(
            instance_type=self.instance_type.instance_type,
            region=region,
            days=30,
            profile=profile
        )
        self.app.push_screen(modal)

    def action_show_optimization(self) -> None:
        """Show cost optimization recommendations modal"""
        # Get region from app
        region = getattr(self.app, 'current_region', 'us-east-1')
        profile = getattr(self.app, 'settings', None)
        profile = profile.aws_profile if profile else None

        # Open optimization modal with default usage pattern
        modal = OptimizationModal(
            instance_type=self.instance_type.instance_type,
            region=region,
            usage_pattern="standard",
            profile=profile
        )
        self.app.push_screen(modal)

    def action_show_region_comparison(self) -> None:
        """Show region comparison selector modal"""
        # Get region from app
        region = getattr(self.app, 'current_region', 'us-east-1')
        profile = getattr(self.app, 'settings', None)
        profile = profile.aws_profile if profile else None

        # Define callback for when regions are selected
        def on_compare(selected_regions):
            """Open comparison modal with selected regions"""
            comparison_modal = RegionComparisonModal(
                instance_type=self.instance_type.instance_type,
                regions=selected_regions,
                profile=profile
            )
            self.app.push_screen(comparison_modal)

        # Open region selector modal
        selector_modal = RegionSelectorModal(
            instance_type=self.instance_type.instance_type,
            current_region=region,
            profile=profile,
            on_compare=on_compare
        )
        self.app.push_screen(selector_modal)

    def action_back(self) -> None:
        """Go back to instance list"""
        self.dismiss(None)

    def action_quit(self) -> None:
        """Quit application"""
        self.app.exit()

