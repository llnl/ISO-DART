"""
ISO-DART v2.0: Independent System Operator Data Automated Request Tool

Main entry point for the application.
"""

import argparse
import sys
from pathlib import Path
from datetime import datetime, date, timedelta
import logging

# Setup logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def setup_directories():
    """Create necessary directories if they don't exist."""
    dirs = [
        Path("data/CAISO"),
        Path("data/MISO"),
        Path("data/NYISO"),
        Path("data/BPA"),
        Path("data/SPP"),
        Path("data/PJM"),
        Path("data/ISONE"),
        Path("data/ERCOT"),
        Path("data/weather"),
        Path("data/solar"),
        Path("raw_data/xml_files"),
        Path("logs"),
    ]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
    logger.info("Directory structure verified")


def validate_date(date_string: str) -> date:
    """Validate and parse date string in YYYY-MM-DD format."""
    try:
        return datetime.strptime(date_string, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(f"Invalid date format: {date_string}. Use YYYY-MM-DD")


def calculate_end_date(start_date: date, duration: int) -> date:
    """Calculate end date from start date and duration."""
    return start_date + timedelta(days=duration)


def handle_caiso(args):
    """Handle CAISO-specific data download logic."""
    from lib.iso.caiso import CAISOClient, Market

    logger.info(f"Processing CAISO data request: {args.data_type}")

    client = CAISOClient()
    success = False

    try:
        end_date = calculate_end_date(args.start, args.duration)

        # Map string market to enum
        market_map = {
            "dam": Market.DAM,
            "rtm": Market.RTM,
            "rtd": Market.RTD,
            "hasp": Market.HASP,
            "rtpd": Market.RTPD,
            "ruc": Market.RUC,
            "actual": Market.ACTUAL,
        }

        if args.data_type == "lmp":
            if not args.market:
                logger.error("Market type required for LMP data")
                return False

            market = market_map.get(args.market.lower())
            if not market:
                logger.error(f"Invalid market: {args.market}")
                return False

            logger.info(f"Downloading {market.value} LMP data...")
            success = client.get_lmp(market, args.start, end_date)

        elif args.data_type == "load-forecast":
            if not args.market:
                logger.error("Market type required for load forecast data")
                return False

            market = market_map.get(args.market.lower())
            if market not in [Market.DAM, Market.RTM, Market.ACTUAL]:
                logger.error(f"Invalid market for load forecast: {args.market}")
                return False

            logger.info(f"Downloading {market.value} load forecast...")
            success = client.get_load_forecast(market, args.start, end_date)

        elif args.data_type == "system-load":
            if not args.market:
                logger.error("Market type required for system load data")
                return False

            market = market_map.get(args.market.lower())
            if market not in [Market.DAM, Market.RTM, Market.RUC, Market.HASP]:
                logger.error(f"Invalid market for system load: {args.market}")
                return False

            logger.info(f"Downloading {market.value} system load...")
            success = client.get_system_load(market, args.start, end_date)

        elif args.data_type == "wind-solar":
            logger.info("Downloading wind and solar summary...")
            success = client.get_wind_solar_summary(args.start, end_date)

        elif args.data_type == "renewable-forecast":
            market = market_map.get((args.market or "actual").lower())
            if market not in [Market.ACTUAL, Market.DAM, Market.HASP, Market.RTD, Market.RTM]:
                logger.error(f"Invalid market for renewable forecast: {args.market}")
                return False
            logger.info(f"Downloading CAISO {market.value} Wind & Solar forecast/actuals...")
            success = client.get_renewable_forecast(market, args.start, end_date)

        elif args.data_type == "production-curtailments":
            logger.info(
                f"Downloading CAISO 5-min production & curtailments for {args.start.year}..."
            )
            success = client.get_production_and_curtailments(args.start.year)

        elif args.data_type == "monthly-curtailments":
            logger.info("Downloading CAISO monthly curtailments CSV...")
            success = client.get_monthly_curtailments()

        elif args.data_type == "fuel-prices":
            logger.info("Downloading fuel prices...")
            success = client.get_fuel_prices(args.start, end_date)

        elif args.data_type == "ghg-prices":
            logger.info("Downloading GHG allowance prices...")
            success = client.get_ghg_allowance_prices(args.start, end_date)

        elif args.data_type == "as-prices":
            if not args.market:
                logger.error("Market type required for AS prices")
                return False

            market = market_map.get(args.market.lower())
            if market not in [Market.DAM, Market.RTM]:
                logger.error(f"Invalid market for AS prices: {args.market}")
                return False

            logger.info(f"Downloading {market.value} AS prices...")
            success = client.get_ancillary_services_prices(market, args.start, end_date)

        elif args.data_type == "as-requirements":
            if not args.market:
                logger.error("Market type required for AS requirements")
                return False

            market = market_map.get(args.market.lower())
            if market not in [Market.DAM, Market.HASP, Market.RTM]:
                logger.error(f"Invalid market for AS requirements: {args.market}")
                return False

            logger.info(f"Downloading {market.value} AS requirements...")
            success = client.get_ancillary_services_requirements(market, args.start, end_date)

        elif args.data_type == "as-results":
            if not args.market:
                logger.error("Market type required for AS results")
                return False

            market = market_map.get(args.market.lower())
            if market not in [Market.DAM, Market.HASP, Market.RTM]:
                logger.error(f"Invalid market for AS results: {args.market}")
                return False

            logger.info(f"Downloading {market.value} AS results...")
            success = client.get_ancillary_services_results(market, args.start, end_date)

        elif args.data_type == "curtailed-nonop":
            kind = getattr(args, "caiso_report_kind", "both")
            logger.info(
                f"Downloading CAISO curtailed/non-operational generator reports (kind={kind})..."
            )
            success = client.get_curtailed_non_operational_reports(args.start, end_date, kind=kind)

        elif args.data_type == "intertie-prices":
            logger.info("Downloading intertie constraint shadow prices...")
            success = client.get_intertie_constraint_shadow_prices(args.start, end_date)

        elif args.data_type == "mpm-status":
            if not args.market:
                logger.error("Market type required for MPM status")
                return False

            market = market_map.get(args.market.lower())
            if market not in [Market.DAM, Market.HASP, Market.RTPD]:
                logger.error(f"Invalid market for MPM status: {args.market}")
                return False
            logger.info("Downloading Market Power Mitigation (MPM) Status...")
            success = client.get_market_power_mitigation(market, args.start, end_date)

        elif args.data_type == "flex-ramp-req":
            logger.info("Downloading Flexible Ramping Requirements...")
            success = client.get_flex_ramp_requirements(args.start, end_date)

        elif args.data_type == "flex-ramp-awards":
            logger.info("Downloading Flexible Ramping Aggregated Awards...")
            success = client.get_flex_ramp_awards(args.start, end_date)

        elif args.data_type == "flex-ramp-curves":
            logger.info("Downloading Flexible Ramping Demand Curves...")
            success = client.get_flex_ramp_demand_curve(args.start, end_date)

        elif args.data_type == "eim-transfer":
            logger.info("Downloading Energy Imbalance Market (EIM) Transfer data...")
            success = client.get_eim_transfer(args.start, end_date)

        elif args.data_type == "eim-transfer-limits":
            logger.info("Downloading Energy Imbalance Market (EIM) Transfer Limits...")
            success = client.get_eim_transfer_limits(args.start, end_date)

        elif args.data_type == "operating-reserves":
            logger.info("Downloading Actual Operating Reserves...")
            success = client.get_operating_reserves(args.start, end_date)

        elif args.data_type == "point-tie-prices":
            if not args.market:
                logger.error("Market type required for Scheduling Point Tie Prices")
                return False

            market = market_map.get(args.market.lower())
            if market not in [Market.DAM, Market.RTPD]:
                logger.error(f"Invalid market for Scheduling Point Tie Prices: {args.market}")
                return False
            logger.info("Downloading Scheduling Point Tie Prices...")
            success = client.get_scheduling_point_tie_prices(market, args.start, end_date)

        elif args.data_type == "advisory-demand-forecast":
            logger.info("Downloading Advisory Demand Forecast...")
            success = client.get_advisory_demand_forecast(args.start, end_date)

        elif args.data_type == "transmission-interface-usage":
            if not args.market:
                logger.error(
                    "Market type is required for Transmission Interface Usage "
                    "(use --market dam or --market hasp)"
                )
                return False

            market = market_map.get(args.market.lower())
            if market not in {Market.DAM, Market.HASP}:
                logger.error(
                    "Transmission Interface Usage only supports " "--market dam or --market hasp"
                )
                return False

            transmission_interface = getattr(
                args,
                "transmission_interface",
                "ALL",
            )
            direction = getattr(args, "ti_direction", "ALL")

            logger.info(
                "Downloading %s Transmission Interface Usage " "(interface=%s, direction=%s)...",
                market.value,
                transmission_interface,
                direction,
            )

            success = client.get_transmission_interface_usage(
                market=market,
                start_date=args.start,
                end_date=end_date,
                transmission_interface=transmission_interface,
                direction=direction,
            )

        else:
            logger.error(f"Unknown CAISO data type: {args.data_type}")
            logger.info(
                "Available types: lmp, load-forecast, system-load, wind-solar, fuel-prices, ghg-prices, as-prices, "
                "as-requirements, curtailed-nonop, intertie-prices, 'transmission-interface-usage', mpm-status, flex-ramp-req,"
                "flex-ramp-awards, flex-ramp-curves, eim-transfer, eim-transfer-limits,"
                "operating-reserves, point-tie-prices, advisory-demand-forecast"
            )
            return False

        if success:
            logger.info(f"✅ CAISO data downloaded successfully to data/CAISO/")
        else:
            logger.error("❌ CAISO data download failed")

        return success

    except Exception as e:
        logger.error(f"Error downloading CAISO data: {e}", exc_info=True)
        return False

    finally:
        client.cleanup()


def handle_miso(args):
    """Handle MISO-specific data download logic."""
    from lib.iso.miso import MISOConfig, MISOClient

    logger.info(f"Processing MISO data request: {args.data_type}")

    config = MISOConfig.load()
    client = MISOClient(config)

    try:
        data = None
        filename = None

        if args.data_type == "lmp":
            # LMP types: da_exante, da_expost, rt_exante, rt_expost
            lmp_type = getattr(args, "lmp_type", "da_exante")
            logger.info(f"Downloading MISO {lmp_type} LMP data...")

            data = client.get_lmp(lmp_type=lmp_type, start_date=args.start, duration=args.duration)
            filename = f"miso_{lmp_type}_lmp_{args.start}.csv"

        elif args.data_type == "mcp":
            # MCP types: asm_da_exante, asm_da_expost, asm_rt_exante, asm_rt_expost, asm_rt_summary
            mcp_type = getattr(args, "mcp_type", "asm_da_exante")
            logger.info(f"Downloading MISO {mcp_type} MCP data...")

            data = client.get_mcp(mcp_type=mcp_type, start_date=args.start, duration=args.duration)
            filename = f"miso_{mcp_type}_mcp_{args.start}.csv"

        elif args.data_type == "load":
            # Load types: da_demand, rt_forecast, rt_actual, rt_state_estimator
            load_type = getattr(args, "load_type", "rt_actual")
            logger.info(f"Downloading MISO {load_type} load data...")

            data = client.get_demand(
                demand_type=load_type,
                start_date=args.start,
                duration=args.duration,
                time_resolution="daily",
            )
            filename = f"miso_{load_type}_load_{args.start}.csv"

        elif args.data_type == "load-forecast":
            logger.info("Downloading MISO medium-term load forecast...")

            data = client.get_load_forecast(
                start_date=args.start, duration=args.duration, time_resolution="daily"
            )
            filename = f"miso_load_forecast_{args.start}.csv"

        elif args.data_type == "fuel-mix":
            logger.info("Downloading MISO fuel on the margin...")

            data = client.get_fuel_mix(start_date=args.start, duration=args.duration)
            filename = f"miso_fuel_mix_{args.start}.csv"

        elif args.data_type == "generation":
            # Generation types: da_cleared_physical, da_cleared_virtual, da_fuel_type,
            # da_offered_ecomax, da_offered_ecomin, rt_cleared, rt_committed_ecomax,
            # rt_fuel_margin, rt_fuel_type, rt_offered_ecomax
            gen_type = getattr(args, "gen_type", "rt_fuel_type")
            logger.info(f"Downloading MISO {gen_type} generation data...")

            data = client.get_generation(
                gen_type=gen_type, start_date=args.start, duration=args.duration
            )
            filename = f"miso_{gen_type}_generation_{args.start}.csv"

        elif args.data_type == "interchange":
            # Interchange types: da_net_scheduled, rt_net_actual, rt_net_scheduled, historical
            interchange_type = getattr(args, "interchange_type", "rt_net_actual")
            logger.info(f"Downloading MISO {interchange_type} interchange data...")

            data = client.get_interchange(
                interchange_type=interchange_type, start_date=args.start, duration=args.duration
            )
            filename = f"miso_{interchange_type}_interchange_{args.start}.csv"

        elif args.data_type == "outages":
            # Outage types: forecast, rt_outage
            outage_type = getattr(args, "outage_type", "rt_outage")
            logger.info(f"Downloading MISO {outage_type} data...")

            data = client.get_outages(
                outage_type=outage_type, start_date=args.start, duration=args.duration
            )
            filename = f"miso_{outage_type}_{args.start}.csv"

        elif args.data_type == "binding-constraints":
            logger.info("Downloading MISO binding constraints...")

            data = client.get_binding_constraints(start_date=args.start, duration=args.duration)
            filename = f"miso_binding_constraints_{args.start}.csv"

        else:
            logger.error(f"Unknown MISO data type: {args.data_type}")
            logger.info(
                "Available types: lmp, mcp, load, load-forecast, fuel-mix, generation, "
                "interchange, outages, binding-constraints"
            )
            return False

        # Save data if we got any
        if data:
            client.save_to_csv(data, filename)
            logger.info(f"✅ MISO data downloaded successfully to data/MISO/{filename}")
            return True
        else:
            logger.error("❌ MISO data download failed - no data returned")
            return False

    except Exception as e:
        logger.error(f"Error downloading MISO data: {e}", exc_info=True)
        return False


def handle_nyiso(args):
    """Handle NYISO-specific data download logic."""
    from lib.iso.nyiso import NYISOClient, NYISOMarket

    logger.info(f"Processing NYISO data request: {args.data_type}")

    client = NYISOClient()
    success = False

    try:
        # Map string market to enum
        market = None
        if args.market:
            market_map = {"dam": NYISOMarket.DAM, "rtm": NYISOMarket.RTM}
            market = market_map.get(args.market.lower())

        if args.data_type == "lbmp":
            if not market:
                logger.error("Market type required for LBMP data")
                return False

            # Default to zonal if not specified
            level = getattr(args, "level", "zonal")
            logger.info(f"Downloading NYISO {market.value} {level} LBMP...")
            success = client.get_lbmp(market, level, args.start, args.duration)

        elif args.data_type == "load":
            # Default to actual load
            load_type = getattr(args, "load_type", "actual")
            logger.info(f"Downloading NYISO {load_type} load data...")
            success = client.get_load_data(load_type, args.start, args.duration)

        elif args.data_type == "fuel-mix":
            logger.info("Downloading NYISO fuel mix...")
            success = client.get_fuel_mix(args.start, args.duration)

        elif args.data_type == "btm-solar":
            logger.info("Downloading NYISO BTM solar...")
            success = client.get_btm_solar(args.start, args.duration)

        elif args.data_type == "interface-flows":
            logger.info("Downloading NYISO interface flows...")
            success = client.get_interface_flows(args.start, args.duration)

        elif args.data_type == "as-prices":
            if not market:
                logger.error("Market type required for AS prices")
                return False

            logger.info(f"Downloading NYISO {market.value} AS prices...")
            success = client.get_ancillary_services_prices(market, args.start, args.duration)

        elif args.data_type == "bid":
            # Default to generator bid data
            bid_type = getattr(args, "bid_type", "generator")
            logger.info(f"Downloading NYISO {bid_type} bid data...")
            success = client.get_bid_data(bid_type, args.start, args.duration)

        elif args.data_type == "outages":
            # NYISO publishes several "outage" products:
            #   - Real-time transmission line scheduled/actual outages (P-54A/P-54B)
            #   - Day-ahead scheduled outages (P-54C)
            #   - Consolidated outage schedules CSV (P-14B)
            #   - Generation maintenance report (P-15)
            outage_type = getattr(args, "outage_type", None)

            if outage_type in {"outage-schedule", "schedule"}:
                logger.info("Downloading NYISO Outage Schedules CSV (P-14B)...")
                success = client.get_outage_schedule(args.start, args.duration)

            elif outage_type in {"gen-maint", "generation-maintenance", "maintenance"}:
                logger.info("Downloading NYISO Generation Maintenance Report (P-15)...")
                success = client.get_generation_maintenance_report(args.start, args.duration)

            else:
                # Transmission line outage feeds require a market selection (DAM or RTM)
                if not market:
                    logger.error(
                        "Market type required for NYISO transmission outage feeds (use --market dam|rtm), "
                        "or set --outage-type outage-schedule|gen-maint for the schedule/maintenance CSVs."
                    )
                    return False

                if market == NYISOMarket.DAM:
                    outage_type = None
                    logger.info(f"Downloading NYISO {market.value} outage data...")
                else:
                    # Default to actual if not specified (outage type only for RTM)
                    outage_type = outage_type or "actual"
                    logger.info(f"Downloading NYISO {market.value} {outage_type} outage data...")

                success = client.get_outages(
                    market,
                    outage_type=outage_type,
                    start_date=args.start,
                    duration=args.duration,
                )

        elif args.data_type == "constraints":
            if not market:
                logger.error("Market type required for constraints data")
                return False

            logger.info(f"Downloading NYISO {market.value} constraint data...")
            success = client.get_constraints(market, args.start, args.duration)

        else:
            logger.error(f"Unknown NYISO data type: {args.data_type}")
            logger.info(
                "Available types: lbmp, load, fuel-mix, btm-solar, interface-flows, as-prices, bid, outages, constraints"
            )
            return False

        if success:
            logger.info(f"✅ NYISO data downloaded successfully to data/NYISO/")
        else:
            logger.error("❌ NYISO data download failed")

        return success

    except Exception as e:
        logger.error(f"Error downloading NYISO data: {e}", exc_info=True)
        return False

    finally:
        client.cleanup()


def handle_bpa(args):
    """Handle BPA-specific data download logic."""
    from lib.iso.bpa import BPAClient, get_bpa_data_availability

    logger.info(f"Processing BPA data request: {args.data_type}")

    # Show BPA limitations
    info = get_bpa_data_availability()
    logger.warning(f"BPA Data Limitation: {info['temporal_coverage']}")

    client = BPAClient()
    # Optional: list available BPA transmission paths and exit
    if getattr(args, "list_bpa_paths", False):
        try:
            available = client.list_paths() if hasattr(client, "list_paths") else None
            if not available:
                logger.error("BPA client does not support list_paths(). Update lib/iso/bpa.py.")
                return False
            print("\nBPA Transmission Paths (ReportIDs)")
            print("Flowgates:")
            for rid in available.get("Flowgate") or available.get("flowgates") or []:
                print(f"  - {rid}")
            print("\nInterties:")
            for rid in available.get("Intertie") or available.get("interties") or []:
                print(f"  - {rid}")
            return True
        except Exception as e:
            logger.error(f"Failed to list BPA paths: {e}")
            return False

    success = False

    try:
        # Calculate date range
        from datetime import date, timedelta

        end_date = calculate_end_date(args.start, args.duration)

        # Route to appropriate method based on data type
        if args.data_type == "wind_gen_total_load":
            logger.info("Downloading BPA wind, generation and total load data...")
            success = client.get_wind_gen_total_load(
                args.start.year, start_date=args.start, end_date=end_date
            )

        elif args.data_type == "reserves_deployed":
            logger.info("Downloading BPA reserves deployed data...")
            success = client.get_reserves_deployed(
                args.start.year, start_date=args.start, end_date=end_date
            )

        elif args.data_type == "outages":
            logger.info("Downloading BPA outages data...")
            success = client.get_outages(args.start.year, start_date=args.start, end_date=end_date)

        elif args.data_type == "transmission_paths":
            # Requires --path-kind and --path-id
            if not args.path_kind or not args.path_id:
                logger.error(
                    "For BPA transmission_paths you must provide --path-kind (flowgate|intertie) and --path-id"
                )
                print(
                    "\n❌ Missing arguments: --path-kind and --path-id are required for BPA transmission_paths"
                )
                return False

            from lib.iso.bpa import BPAPathsKind  # enum in BPA client

            kind = (
                BPAPathsKind.FLOWGATE
                if args.path_kind.lower() == "flowgate"
                else BPAPathsKind.INTERTIE
            )

            logger.info(
                f"Downloading BPA transmission paths: {kind.value}/{args.path_id} for {args.start.year}..."
            )
            success = client.get_transmission_paths(
                kind=kind,
                report_id=args.path_id,
                year=args.start.year,
                start_date=args.start,
                end_date=end_date,
                combine_months=True,
            )

        else:
            logger.error(f"Unknown BPA data type: {args.data_type}")
            logger.info("Available types: wind_gen_total_load, reserves_deployed, outages, all")
            return False

        if success:
            logger.info(f"✅ BPA data downloaded successfully to data/BPA/")
            print(f"\n✅ BPA data downloaded successfully!")
            print(f"   Location: data/BPA/")
            print(f"   Resolution: {info['temporal_resolution']}")
            print(f"   Coverage: {info['temporal_coverage']}")
        else:
            logger.error("❌ BPA data download failed")
            print(f"\n❌ BPA data download failed. Check logs for details.")

        return success

    except Exception as e:
        logger.error(f"Error downloading BPA data: {e}", exc_info=True)
        print(f"\n❌ Error downloading BPA data: {e}")
        return False

    finally:
        client.cleanup()


def handle_spp(args):
    """Handle SPP-specific data download logic."""
    from lib.iso.spp import SPPClient, SPPMarket

    logger.info(f"Processing SPP data request: {args.data_type}")

    client = SPPClient()
    success = False

    try:
        end_date = calculate_end_date(args.start, args.duration)

        # Map string market to enum
        market = None
        if args.market:
            market_map = {"dam": SPPMarket.DAM, "rtbm": SPPMarket.RTBM}
            market = market_map.get(args.market.lower())

        if args.data_type == "lmp":
            if not market:
                logger.error("Market type required for LMP data")
                return False

            # Default is by settlement location unless --by-bus is specified
            by_location = not getattr(args, "by_bus", False)

            location_type = "by bus" if args.by_bus else "by settlement location"
            logger.info(f"Downloading SPP {market.value} LMP data {location_type}...")
            success = client.get_lmp(market, args.start, end_date, by_location=by_location)

        elif args.data_type == "mcp":
            if not market:
                logger.error("Market type required for MCP data")
                return False

            logger.info(f"Downloading SPP {market.value} MCP data...")
            success = client.get_mcp(market, args.start, end_date)

        elif args.data_type == "operating-reserves":
            logger.info("Downloading SPP Operating Reserves data...")
            success = client.get_operating_reserves(args.start, end_date)

        elif args.data_type == "binding-constraints":
            if not market:
                logger.error("Market type required for Binding Constraints data")
                return False

            logger.info(f"Downloading SPP {market.value} Binding Constraints data...")
            success = client.get_binding_constraints(market, args.start, end_date)

        elif args.data_type == "fuel-on-margin":
            logger.info("Downloading SPP Fuel On Margin data...")
            success = client.get_fuel_on_margin(args.start, end_date)

        elif args.data_type == "short-term-load-forecast":
            logger.info("Downloading SPP short-term load forecast data...")
            success = client.get_load_forecast(args.start, end_date, forecast_type="stlf")

        elif args.data_type == "medium-term-load-forecast":
            logger.info("Downloading SPP medium-term load forecast data...")
            success = client.get_load_forecast(args.start, end_date, forecast_type="mtlf")

        elif args.data_type == "short-term-resource-forecast":
            logger.info("Downloading SPP short-term resource (solar + wind) forecast data...")
            success = client.get_resource_forecast(args.start, end_date, forecast_type="strf")

        elif args.data_type == "medium-term-resource-forecast":
            logger.info("Downloading SPP medium-term resource (solar + wind) forecast data...")
            success = client.get_resource_forecast(args.start, end_date, forecast_type="mtrf")

        elif args.data_type == "market-clearing":
            logger.info("Downloading SPP Market Clearing data...")
            success = client.get_market_clearing(args.start, end_date)

        elif args.data_type == "virtual-clearing":
            logger.info("Downloading SPP Virtual Clearing data...")
            success = client.get_virtual_clearing(args.start, end_date)

        elif args.data_type == "ver-curtailments":
            logger.info("Downloading SPP 5-min VER Curtailments...")
            success = client.get_ver_curtailments(args.start, end_date)

        elif args.data_type == "gen-mix":
            logger.info("Downloading SPP 5-min historical Generation Mix...")
            success = client.get_generation_mix(args.start, end_date)

        elif args.data_type == "gen-outages":
            logger.info("Downloading SPP hourly Generation Outage Capacity by fuel...")
            success = client.get_generation_outages(args.start, end_date)

        elif args.data_type == "gen-capacity":
            logger.info("Downloading SPP hourly Generation Capacity by fuel type...")
            success = client.get_hourly_generation_capacity(args.start, end_date)

        else:
            logger.error(f"Unknown SPP data type: {args.data_type}")
            logger.info(
                "Available types: lmp, mcp, operating-reserves, binding-constraints, fuel-on-margin, "
                "short-term-load-forecast, medium-term-load-forecast, short-term-resource-forecast, "
                "medium-term-resource-forecast, market-clearing, virtual-clearing"
            )
            return False

        if success:
            logger.info(f"✅ SPP data downloaded successfully to data/SPP/")
        else:
            logger.warning("⚠️  SPP data download incomplete")

        return success

    except Exception as e:
        logger.error(f"Error downloading SPP data: {e}", exc_info=True)
        return False

    finally:
        client.cleanup()


def handle_pjm(args):
    """Handle PJM-specific data download logic."""
    from lib.iso.pjm import PJMClient, PJMConfig

    logger.info(f"Processing PJM data request: {args.data_type}")

    config = PJMConfig.load()
    client = PJMClient(config)
    success = False

    try:
        end_date = calculate_end_date(args.start, args.duration)

        if args.data_type == "lmp":
            # LMP types: da_hourly, rt_5min, rt_hourly
            lmp_type = getattr(args, "lmp_type", "da_hourly")
            pnode_id = getattr(args, "pnode_id", None)

            logger.info(f"Downloading PJM {lmp_type} LMP data...")
            if pnode_id:
                logger.info(f"Filtering by pricing node: {pnode_id}")

            success = client.get_lmp(
                lmp_type=lmp_type, start_date=args.start, duration=args.duration, pnode_id=pnode_id
            )

        elif args.data_type == "load-forecast":
            # Forecast types: 5min, historical, 7day
            forecast_type = getattr(args, "forecast_type", "historical")
            logger.info(f"Downloading PJM {forecast_type} load forecast...")

            success = client.get_load_forecast(
                forecast_type=forecast_type, start_date=args.start, duration=args.duration
            )

        elif args.data_type == "hourly-load":
            # Load types: estimated, metered, preliminary
            load_type = getattr(args, "load_type", "metered")
            logger.info(f"Downloading PJM {load_type} hourly load...")

            success = client.get_hourly_load(
                load_type=load_type, start_date=args.start, duration=args.duration
            )

        elif args.data_type == "renewable":
            # Renewable types: solar, wind
            renewable_type = getattr(args, "renewable_type", "wind")
            logger.info(f"Downloading PJM {renewable_type} generation...")

            success = client.get_renewable_generation(
                renewable_type=renewable_type, start_date=args.start, duration=args.duration
            )

        elif args.data_type == "ancillary-services":
            # AS types: hourly, 5min, reserve_market
            as_type = getattr(args, "as_type", "hourly")
            logger.info(f"Downloading PJM {as_type} ancillary services...")

            success = client.get_ancillary_services(
                as_type=as_type, start_date=args.start, duration=args.duration
            )

        elif args.data_type == "outages":
            logger.info("Downloading PJM generation outages...")
            success = client.get_outages_and_limits(
                data_type="outages", start_date=args.start, duration=args.duration
            )

        elif args.data_type == "transfer-limits":
            logger.info("Downloading PJM RTO transfer limits and flows...")
            success = client.get_outages_and_limits(
                data_type="transfer_limits", start_date=args.start, duration=args.duration
            )

        else:
            logger.error(f"Unknown PJM data type: {args.data_type}")
            logger.info(
                "Available types: lmp, load-forecast, hourly-load, renewable, "
                "ancillary-services, outages, transfer-limits"
            )
            return False

        if success:
            logger.info(f"✅ PJM data downloaded successfully to data/PJM/")
        else:
            logger.error("❌ PJM data download failed")

        return success

    except Exception as e:
        logger.error(f"Error downloading PJM data: {e}", exc_info=True)
        return False

    finally:
        client.cleanup()


def handle_ercot(args):
    """Handle ERCOT-specific data download logic."""
    from lib.iso.ercot import ERCOTConfig, ERCOTClient

    logger.info(f"Processing ERCOT data request: {args.data_type}")

    config = ERCOTConfig.load()
    client = ERCOTClient(config)

    def _save(payload, label):
        """Save an ERCOT Report payload to CSV. Returns success bool."""
        if not payload:
            logger.error("ERCOT data download failed - no data returned")
            return False
        data = list(payload.get("data") or [])
        if not data:
            logger.warning("ERCOT %s returned 0 records", label)
            return False
        filename = f"ercot_{label}_{args.start}.csv"
        out = client.save_report_to_csv(payload, filename)
        if out:
            logger.info(f"ERCOT {label} data downloaded successfully to {out}")
            return True
        logger.error("Failed to save ERCOT %s data", label)
        return False

    try:
        # ERCOT date-range params (operatingDayFrom/To, deliveryDateFrom/To, ...) are
        # inclusive of both endpoints, so the end date is exclusive to return exactly
        # `duration` operating days.
        end_date = calculate_end_date(args.start, max(args.duration - 1, 0))
        settlement_point = getattr(args, "settlement_point", None)
        service = getattr(args, "service", None)

        if args.data_type == "lmp":
            # LMP types: dam_hourly, dam_settlement_point, sced, rtd, electrical_bus, settlement_point
            lmp_type = getattr(args, "lmp_type", "sced")
            sp_params = {"settlementPoint": settlement_point} if settlement_point else None

            if lmp_type == "dam_hourly":
                logger.info("Downloading ERCOT DAM Hourly LMPs (by bus)...")
                payload = client.get_dam_hourly_lmps(args.start, end_date)
                return _save(payload, "dam_hourly_lmp")

            elif lmp_type == "dam_settlement_point":
                logger.info(
                    "Downloading ERCOT DAM Settlement Point Prices (by load zone/hub/node)..."
                )
                sp_name = getattr(args, "settlement_point_name", None)
                sp_type = getattr(args, "settlement_point_type", None)
                payload = client.get_dam_settlement_point_prices(
                    args.start,
                    end_date,
                    settlement_point_name=sp_name,
                    settlement_point_type=sp_type,
                )
                label = "dam_settlement_point_prices"
                if sp_name:
                    label += f"_{sp_name.lower()}"
                elif sp_type:
                    label += f"_{sp_type.lower()}"
                return _save(payload, label)

            elif lmp_type == "sced":
                # SCED uses timestamp params - convert date to datetime for full day coverage
                start_dt = datetime.combine(args.start, datetime.min.time())
                end_dt = datetime.combine(end_date, datetime.max.time())
                logger.info("Downloading ERCOT SCED LMPs (node/zone/hub)...")
                payload = client.get_sced_lmps_node_zone_hub(start_dt, end_dt, params=sp_params)
                return _save(payload, "sced_lmp_node_zone_hub")

            elif lmp_type == "rtd":
                # RTD uses timestamp params - convert date to datetime for full day coverage
                start_dt = datetime.combine(args.start, datetime.min.time())
                end_dt = datetime.combine(end_date, datetime.max.time())
                logger.info("Downloading ERCOT RTD LMPs (node/zone/hub)...")
                payload = client.get_rtd_lmps_node_zone_hub(start_dt, end_dt, params=sp_params)
                return _save(payload, "rtd_lmp_node_zone_hub")

            elif lmp_type == "electrical_bus":
                logger.info("Downloading ERCOT SCED LMPs (electrical bus)...")
                payload = client.get_sced_lmps_electrical_bus(args.start, end_date)
                return _save(payload, "sced_lmp_electrical_bus")

            elif lmp_type == "settlement_point":
                logger.info("Downloading ERCOT Settlement Point Prices (15-minute intervals)...")
                payload = client.get_settlement_point_prices(args.start, end_date, params=sp_params)
                return _save(payload, "settlement_point_prices")

            else:
                logger.error(f"Invalid ERCOT LMP type: {lmp_type}")
                logger.info(
                    "Available ERCOT LMP types: dam_hourly, dam_settlement_point, sced, rtd, "
                    "electrical_bus, settlement_point"
                )
                return False

        elif args.data_type == "load":
            # Load types: weather_zone, forecast_zone, load_summary, native_load
            load_type = getattr(args, "load_type", "forecast_zone")

            if load_type == "weather_zone":
                logger.info("Downloading ERCOT actual system load by weather zone...")
                payload = client.get_actual_system_load_by_weather_zone(args.start, end_date)
                return _save(payload, "system_load_weather_zone")

            elif load_type == "forecast_zone":
                logger.info("Downloading ERCOT actual system load by forecast zone...")
                payload = client.get_actual_system_load_by_forecast_zone(args.start, end_date)
                return _save(payload, "system_load_forecast_zone")

            elif load_type == "load_summary":
                logger.info("Downloading ERCOT 2-day aggregated load summary...")
                payload = client.get_load_summary_2day_aggregated(args.start, end_date)
                return _save(payload, "load_summary")

            elif load_type == "native_load":
                logger.info("Downloading ERCOT native load (8 weather zones, public archive)...")
                payload = client.get_native_load(args.start, end_date)
                return _save(payload, "native_load")

            else:
                logger.error(f"Invalid ERCOT load type: {load_type}")
                logger.info(
                    "Available ERCOT load types: weather_zone, forecast_zone, "
                    "load_summary, native_load"
                )
                return False

        elif args.data_type == "ancillary-services":
            # AS types: dam_cleared, dam_offers, sced_offers, resource_capacity, requirements
            as_type = getattr(args, "as_type", "dam_cleared")

            if as_type == "resource_capacity":
                logger.info("Downloading ERCOT total AS resource capacity...")
                payload = client.get_total_as_resource_capacity(args.start, end_date)
                return _save(payload, "total_as_resource_capacity")

            if as_type in ["requirements", "plan", "dam_plan"]:
                logger.info("Downloading ERCOT DAM AS requirements (procurement plan)...")
                payload = client.get_dam_ancillary_service_plan(args.start, end_date)
                return _save(payload, "dam_as_requirements")

            if not service:
                logger.error(
                    "--service is required for ERCOT ancillary services "
                    "(e.g., REGUP, NSPIN, RRSPFR). Not required for --as-type requirements"
                )
                return False

            if as_type == "dam_cleared":
                logger.info(f"Downloading ERCOT DAM cleared ancillary service ({service})...")
                payload = client.get_dam_cleared_ancillary_service(service, args.start, end_date)
                return _save(payload, f"dam_cleared_as_{service.lower()}")

            elif as_type == "dam_offers":
                logger.info(f"Downloading ERCOT DAM ancillary service offers ({service})...")
                payload = client.get_dam_ancillary_service_offers(service, args.start, end_date)
                return _save(payload, f"dam_as_offers_{service.lower()}")

            elif as_type == "sced_offers":
                logger.info(f"Downloading ERCOT SCED ancillary service offers ({service})...")
                payload = client.get_sced_ancillary_service_offers(service, args.start, end_date)
                return _save(payload, f"sced_as_offers_{service.lower()}")

            else:
                logger.error(f"Invalid ERCOT ancillary services type: {as_type}")
                logger.info(
                    "Available ERCOT AS types: dam_cleared, dam_offers, sced_offers, "
                    "resource_capacity, requirements"
                )
                return False

        elif args.data_type == "outages":
            logger.info("Downloading ERCOT hourly resource outage capacity...")
            payload = client.get_hourly_resource_outage_capacity(args.start, end_date)
            return _save(payload, "hourly_resource_outage_capacity")

        elif args.data_type == "demand-response":
            # DR types: load_resources (NP3-108), ers (NP3-107)
            dr_type = getattr(args, "dr_type", "load_resources")

            if dr_type == "load_resources":
                logger.info(
                    f"Downloading ERCOT monthly demand response from load resources (NP3-108) "
                    f"for {args.start.year}-{args.start.month:02d}..."
                )
                payload = client.get_monthly_demand_response(args.start)
                return _save(payload, "demand_response_load_resources")

            elif dr_type == "ers":
                logger.info(
                    f"Downloading ERCOT monthly demand response from ERS (NP3-107) "
                    f"for {args.start.year}-{args.start.month:02d}..."
                )
                report_type_id = getattr(args, "report_type_id", None)
                payload = client.get_monthly_demand_response_ers(args.start, report_type_id)
                return _save(payload, "demand_response_ers")

            else:
                logger.error(f"Invalid ERCOT demand response type: {dr_type}")
                logger.info("Available ERCOT DR types: load_resources, ers")
                return False

        elif args.data_type == "generation":
            # Generation types: wind, wind_geo, wind_5min, solar, solar_geo, sced_gen, sced_smne,
            # fuel_mix, unplanned_outages
            gen_type = getattr(args, "gen_type", "fuel_mix")

            if gen_type == "wind":
                logger.info("Downloading ERCOT wind power production...")
                payload = client.get_wind_power_production(args.start, end_date)
                return _save(payload, "wind_power_production")

            elif gen_type == "wind_geo":
                logger.info("Downloading ERCOT regional wind power production...")
                payload = client.get_wind_power_production_by_geo(args.start, end_date)
                return _save(payload, "wind_power_production_geo")

            elif gen_type == "wind_5min":
                logger.info("Downloading ERCOT 5-min wind power production...")
                start_dt = datetime.combine(args.start, datetime.min.time())
                end_dt = datetime.combine(end_date, datetime.max.time())
                payload = client.get_wind_power_production_5min(start_dt, end_dt)
                return _save(payload, "wind_power_production_5min")

            elif gen_type == "solar":
                logger.info("Downloading ERCOT solar power production...")
                payload = client.get_solar_power_production(args.start, end_date)
                return _save(payload, "solar_power_production")

            elif gen_type == "solar_geo":
                logger.info("Downloading ERCOT regional solar power production...")
                payload = client.get_solar_power_production_by_geo(args.start, end_date)
                return _save(payload, "solar_power_production_geo")

            elif gen_type == "sced_gen":
                logger.info("Downloading ERCOT 60-day SCED generation resource data...")
                start_dt = datetime.combine(args.start, datetime.min.time())
                end_dt = datetime.combine(end_date, datetime.max.time())
                payload = client.get_sced_gen_resource_data(start_dt, end_dt)
                return _save(payload, "sced_gen_resource_data")

            elif gen_type == "sced_smne":
                logger.info("Downloading ERCOT 60-day SCED SMNE generation data...")
                start_dt = datetime.combine(args.start, datetime.min.time())
                end_dt = datetime.combine(end_date, datetime.max.time())
                payload = client.get_sced_smne_gen_resource(start_dt, end_dt)
                return _save(payload, "sced_smne_gen_resource")

            elif gen_type == "fuel_mix":
                logger.info("Downloading ERCOT fuel mix (5-minute intervals)...")
                payload = client.get_fuel_mix(args.start, end_date)
                return _save(payload, "fuel_mix")

            elif gen_type == "unplanned_outages":
                logger.info("Downloading ERCOT unplanned resource outages...")
                # Convert date to datetime for timestamp parameter
                start_dt = datetime.combine(args.start, datetime.min.time())
                end_dt = datetime.combine(end_date, datetime.max.time())
                payload = client.get_unplanned_resource_outages(start_dt, end_dt)
                return _save(payload, "unplanned_resource_outages")

            else:
                logger.error(f"Invalid ERCOT generation type: {gen_type}")
                logger.info(
                    "Available ERCOT generation types: wind, wind_geo, wind_5min, solar, "
                    "solar_geo, sced_gen, sced_smne, fuel_mix, unplanned_outages"
                )
                return False

        elif args.data_type == "system-operations":
            # System ops types: lambda, load_vs_forecast, dam_60d_prices
            ops_type = getattr(args, "ops_type", "lambda")

            if ops_type == "lambda":
                logger.info("Downloading ERCOT actual system lambda...")
                # Convert date to datetime for timestamp parameter
                start_dt = datetime.combine(args.start, datetime.min.time())
                end_dt = datetime.combine(end_date, datetime.max.time())
                payload = client.get_actual_system_lambda(start_dt, end_dt)
                return _save(payload, "actual_system_lambda")

            elif ops_type == "load_vs_forecast":
                logger.info("Downloading ERCOT actual load vs forecast...")
                payload = client.get_system_wide_actual_load_vs_forecast(args.start, end_date)
                return _save(payload, "load_vs_forecast")

            elif ops_type == "dam_60d_prices":
                logger.info("Downloading ERCOT 60-day DAM settlement point prices...")
                sp_params = {"settlementPoint": settlement_point} if settlement_point else None
                payload = client.get_dam_60day_settlement_point_price(
                    args.start, end_date, settlement_point=settlement_point
                )
                return _save(payload, "dam_60d_settlement_point_prices")

            else:
                logger.error(f"Invalid ERCOT system operations type: {ops_type}")
                logger.info(
                    "Available ERCOT system ops types: lambda, load_vs_forecast, dam_60d_prices"
                )
                return False

        elif args.data_type == "transmission":
            # Transmission types: dc_ties, binding_constraints
            trans_type = getattr(args, "trans_type", "dc_ties")

            if trans_type == "dc_ties":
                logger.info("Downloading ERCOT DC tie flows...")
                # Convert date to datetime for timestamp parameter
                start_dt = datetime.combine(args.start, datetime.min.time())
                end_dt = datetime.combine(end_date, datetime.max.time())
                payload = client.get_dc_tie_flows(start_dt, end_dt)
                return _save(payload, "dc_tie_flows")

            elif trans_type == "binding_constraints":
                logger.info("Downloading ERCOT SCED binding transmission constraints...")
                # Convert date to datetime for timestamp parameter
                start_dt = datetime.combine(args.start, datetime.min.time())
                end_dt = datetime.combine(end_date, datetime.max.time())
                payload = client.get_sced_binding_transmission_constraints(start_dt, end_dt)
                return _save(payload, "binding_transmission_constraints")

            else:
                logger.error(f"Invalid ERCOT transmission type: {trans_type}")
                logger.info("Available ERCOT transmission types: dc_ties, binding_constraints")
                return False

        else:
            logger.error(f"Unknown ERCOT data type: {args.data_type}")
            logger.info(
                "Available types: lmp, load, ancillary-services, outages, demand-response, "
                "generation, system-operations, transmission"
            )
            return False

    except Exception as e:
        logger.error(f"Error downloading ERCOT data: {e}", exc_info=True)
        return False

    finally:
        client.cleanup()


def handle_isone(args):
    """Handle ISO-NE-specific data download logic (updated for new ISONEClient)."""
    from lib.iso.isone import ISONEClient

    logger.info(f"Processing ISO-NE data request: {args.data_type}")

    client = ISONEClient()
    start = args.start
    end_excl = start + timedelta(days=args.duration)
    success = False

    def _yyyymmdd(d: date) -> str:
        return d.strftime("%Y%m%d")

    def _download_fivemin_lmp(location_id=None):
        """Download 5-minute RT LMPs via REST (/fiveminutelmp). Saves one JSON per day."""
        out_paths = []
        for d in (start + timedelta(days=i) for i in range(args.duration)):
            day_str = _yyyymmdd(d)
            loc = int(location_id) if location_id is not None else 4000  # ISO-NE Internal Hub
            path = f"fiveminutelmp/day/{day_str}/location/{loc}"
            payload = client._request_json(path, authenticated=True)
            suffix = f"_loc{int(location_id)}" if location_id is not None else ""
            out_path = client.config.data_dir / f"fiveminutelmp_{day_str}{suffix}.json"
            client._save_json(payload, out_path)
            out_paths.append(out_path)
        return out_paths

    def _download_hourly_rcp_final():
        """Download hourly final regulation clearing prices via REST (/hourlyrcp/final)."""
        out_paths = []
        for d in (start + timedelta(days=i) for i in range(args.duration)):
            day_str = _yyyymmdd(d)
            path = f"hourlyrcp/final/day/{day_str}"
            payload = client._request_json(path, authenticated=True)
            out_path = client.config.data_dir / f"hourlyrcp_final_{day_str}.json"
            client._save_json(payload, out_path)
            out_paths.append(out_path)
        return out_paths

    try:
        if args.data_type == "lmp":
            # LMP types: da_hourly, rt_5min
            lmp_type = getattr(args, "lmp_type", "da_hourly")

            if lmp_type == "da_hourly":
                logger.info("Downloading ISO-NE Day-Ahead Hourly LMP (REST)...")
                paths = client.get_hourly_lmp(start, end_excl, market="da", report="final")
                success = bool(paths)

            elif lmp_type == "rt_5min":
                logger.info("Downloading ISO-NE Real-Time 5-Minute LMP (REST)...")
                location_id = getattr(args, "location_id", None)
                paths = _download_fivemin_lmp(location_id=location_id)
                success = bool(paths)

            else:
                logger.error(f"Invalid LMP type: {lmp_type}")
                return False

        elif args.data_type == "ancillary":
            # Ancillary types: 5min_reg, hourly_reg, 5min_reserves, hourly_reserves
            anc_type = getattr(args, "anc_type", "5min_reg")

            if anc_type == "5min_reg":
                logger.info("Downloading ISO-NE 5-Minute Regulation Clearing Prices (Final)...")
                paths = client.get_5min_regulation_prices(start, end_excl)
                success = bool(paths)

            elif anc_type == "hourly_reg":
                logger.info("Downloading ISO-NE Hourly Regulation Clearing Prices (Final)...")
                paths = _download_hourly_rcp_final()
                success = bool(paths)

            elif anc_type == "5min_reserves":
                # Closest supported feed in the new client: Real-Time Hourly Operating Reserve
                location_id = getattr(args, "location_id", 7000)
                logger.info(
                    f"Downloading ISO-NE Real-Time Hourly Operating Reserve (location {location_id})..."
                )
                paths = client.get_real_time_hourly_operating_reserve(
                    start, end_excl, location_id=location_id
                )
                success = bool(paths)

            elif anc_type == "hourly_reserves":
                location_id = getattr(args, "location_id", 7000)
                logger.info(
                    f"Downloading ISO-NE Day-Ahead Hourly Operating Reserve (location {location_id})..."
                )
                paths = client.get_day_ahead_hourly_operating_reserve(
                    start, end_excl, location_id=location_id
                )
                success = bool(paths)

            else:
                logger.error(f"Invalid ancillary type: {anc_type}")
                return False

        elif args.data_type == "demand":
            # Demand types: 5min, hourly_da
            demand_type = getattr(args, "demand_type", "5min")

            if demand_type == "5min":
                logger.info("Downloading ISO-NE 5-Minute System Demand (REST)...")
                paths = client.get_5min_system_demand(start, end_excl)
                success = bool(paths)

            elif demand_type == "hourly_da":
                logger.info("Downloading ISO-NE Day-Ahead Hourly Demand (REST)...")
                paths = client.get_day_ahead_hourly_demand(start, end_excl)
                success = bool(paths)

            else:
                logger.error(f"Invalid demand type: {demand_type}")
                return False

        elif args.data_type == "outages":
            # Outage types: short-term, long-term
            outage_type = getattr(args, "outage_type", "short-term")

            logger.info(f"Downloading ISO-NE {outage_type} Transmission Outage report...")
            paths = client.get_transmission_outages(start, end_excl, outage_type=outage_type)
            success = bool(paths)

        elif args.data_type == "ams":

            logger.info("Downloading ISO-NE Annual Maintenance Schedule (AMS)...")
            paths = client.get_annual_maintenance_schedule(start, end_excl)
            success = bool(paths)

        else:
            logger.error(f"Unknown ISO-NE data type: {args.data_type}")
            logger.info("Available types: lmp, ancillary, demand, outage, ams")
            return False

        if success:
            logger.info("✅ ISO-NE data downloaded successfully.")
        else:
            logger.error("❌ Failed to download ISO-NE data.")

        return success

    except Exception as e:
        logger.error(f"Error processing ISO-NE data: {e}", exc_info=True)
        return False


def handle_weather(args):
    """Handle weather data download logic."""
    from lib.weather.client import WeatherClient
    from datetime import timedelta

    logger.info("Processing weather data request")

    if not args.state:
        logger.error("State code required for weather data")
        return False

    client = WeatherClient()

    # --list-stations: just print available stations and exit
    if getattr(args, "list_stations", False):
        end_date = args.start + timedelta(days=args.duration)
        stations_df = client.find_stations(args.state, args.start, end_date)
        if stations_df.empty:
            print(f"\nNo stations found in {args.state.upper()} for {args.start} – {end_date}")
            return False
        print(f"\nAvailable weather stations in {args.state.upper()} ({len(stations_df)} found):")
        print("-" * 60)
        for _, row in stations_df.iterrows():
            print(
                f"  {row['name']:<40} "
                f"lat={row['latitude']:.3f}  lon={row['longitude']:.3f}  "
                f"elev={row['elevation']:.0f}m"
            )
        print(f'\nUsage: pass --station "<name>" (partial match ok) to select one')
        return True

    try:
        station_name = getattr(args, "station", None)
        logger.info(f"Downloading weather data for {args.state}...")
        success = client.download_weather_data(
            state=args.state,
            start_date=args.start,
            duration=args.duration,
            interactive=False,
            station_name=station_name,
        )

        if success:
            logger.info("✅ Weather data downloaded successfully to data/weather/")
            if getattr(args, "include_solar", False):
                logger.info(f"Downloading solar data for {args.start.year}...")
                client.download_solar_data(year=args.start.year)
        else:
            logger.error("❌ Weather data download failed")

        return success

    except Exception as e:
        logger.error(f"Error downloading weather data: {e}", exc_info=True)
        return False


def main():
    parser = argparse.ArgumentParser(
        description="ISO-DART v2.0 - Download energy market data from ISOs",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Interactive mode
  python isodart.py

  # CAISO Day-Ahead LMP
  python isodart.py --iso caiso --data-type lmp --market dam --start 2024-01-01 --duration 7

  # MISO Wind Generation
  python isodart.py --iso miso --data-type wind --start 2024-01-01 --duration 30

  # SPP Day-Ahead LMP
  python isodart.py --iso spp --data-type lmp --market dam --start 2024-01-01 --duration 7

  # SPP Market Clearing Prices
  python isodart.py --iso spp --data-type mcp --market rtbm --start 2024-01-01 --duration 7

  # SPP Operating Reserves
  python isodart.py --iso spp --data-type operating-reserves --start 2024-01-01 --duration 7

  # BPA Load Data
  python isodart.py --iso bpa --data-type load --start 2024-01-01 --duration 7

  # Weather data
  python isodart.py --data-type weather --state CA --start 2024-01-01 --duration 30

  # ERCOT DAM Settlement Point Prices for Houston load zone
  python isodart.py --iso ercot --data-type lmp --lmp-type dam_settlement_point --settlement-point-name LZ_HOUSTON --start 2024-01-01 --duration 7

  # ERCOT DAM Settlement Point Prices for all load zones
  python isodart.py --iso ercot --data-type lmp --lmp-type dam_settlement_point --settlement-point-type LZ --start 2024-01-01 --duration 7

  # ERCOT SCED LMPs (node/zone/hub) for the North hub
  python isodart.py --iso ercot --data-type lmp --lmp-type sced --settlement-point HB_NORTH --start 2024-01-01 --duration 7

  # ERCOT actual system load by forecast zone
  python isodart.py --iso ercot --data-type load --load-type forecast_zone --start 2024-01-01 --duration 7

  # ERCOT monthly demand response from load resources (NP3-108)
  python isodart.py --iso ercot --data-type demand-response --start 2026-01-01 --duration 1

  # ERCOT monthly demand response from ERS (NP3-107) - if available
  python isodart.py --iso ercot --data-type demand-response --dr-type ers --start 2026-01-01 --duration 1
        """,
    )

    parser.add_argument(
        "--iso",
        choices=["caiso", "miso", "nyiso", "bpa", "spp", "pjm", "isone", "ercot"],
        help="Independent System Operator",
    )

    parser.add_argument(
        "--data-type",
        help="Type of data to download (lmp, load, weather, etc.)",
    )

    parser.add_argument(
        "--market",
        choices=["dam", "rtm", "rtd", "rtbm", "hasp", "rtpd", "ruc", "actual"],
        help="Energy market type (rtbm = Real-Time Balancing Market for SPP)",
    )

    parser.add_argument(
        "--start",
        type=validate_date,
        help="Start date (YYYY-MM-DD)",
    )

    parser.add_argument(
        "--duration",
        type=int,
        help="Duration in days",
    )

    parser.add_argument(
        "--state",
        help="US state 2-letter code (for weather data)",
    )

    parser.add_argument(
        "--caiso-report-kind",
        choices=["am", "prior", "both"],
        default="both",
        help="For CAISO curtailed-nonop: which report flavor to download",
    )

    parser.add_argument(
        "--by-bus",
        action="store_true",
        help="For SPP LMP: Get data by bus instead of by settlement location (default: settlement location)",
    )

    parser.add_argument(
        "--lmp-type",
        choices=[
            "da_exante",
            "da_expost",
            "rt_exante",
            "rt_expost",
            "da_hourly",
            "rt_5min",
            "rt_hourly",
            "dam_hourly",
            "dam_settlement_point",
            "sced",
            "rtd",
            "electrical_bus",
            "settlement_point",
        ],
        help="For MISO, PJM, ISO-NE, and ERCOT LMP: type of LMP data to download",
    )

    parser.add_argument(
        "--mcp-type",
        choices=[
            "asm_da_exante",
            "asm_da_expost",
            "asm_rt_exante",
            "asm_rt_expost",
            "asm_rt_summary",
        ],
        default="asm_da_exante",
        help="For MISO MCP: type of MCP data to download",
    )

    parser.add_argument(
        "--load-type",
        choices=[
            "da_demand",
            "rt_forecast",
            "rt_actual",
            "rt_state_estimator",
            "actual",
            "actual_hourly",
            "iso_forecast",
            "zonal_bid",
            "weather_forecast",
            "estimated",
            "metered",
            "preliminary",
            "weather_zone",
            "forecast_zone",
            "load_summary",
            "native_load",
        ],
        help="For MISO, NYISO, PJM, and ERCOT Load: type of load data to download",
    )

    parser.add_argument(
        "--gen-type",
        choices=[
            "da_cleared_physical",
            "da_cleared_virtual",
            "da_fuel_type",
            "da_offered_ecomax",
            "da_offered_ecomin",
            "rt_cleared",
            "rt_committed_ecomax",
            "rt_fuel_margin",
            "rt_fuel_type",
            "rt_offered_ecomax",
            "wind",
            "wind_geo",
            "wind_5min",
            "solar",
            "solar_geo",
            "sced_gen",
            "sced_smne",
            "fuel_mix",
            "unplanned_outages",
        ],
        default="rt_fuel_type",
        help="For MISO & ERCOT Generation: type of generation data to download",
    )

    parser.add_argument(
        "--interchange-type",
        choices=["da_net_scheduled", "rt_net_actual", "rt_net_scheduled", "historical"],
        default="rt_net_actual",
        help="For MISO Interchange: type of interchange data to download",
    )

    parser.add_argument(
        "--outage-type",
        choices=[
            "forecast",
            "rt_outage",
            "scheduled",
            "actual",
            "gen-maint",
            "outage-schedule",
            "short-term",
            "long-term",
        ],
        help="For MISO, NYISO and ISO-NE Outage: type of outage data to download",
    )

    parser.add_argument(
        "--level",
        choices=["zonal", "generator"],
        default="zonal",
        help="For NYISO LBMP: level of LBMP data to download",
    )

    parser.add_argument(
        "--bid-type",
        choices=["generator", "load", "transaction", "commitment"],
        help="For NYISO Bid: type of bid data to download",
    )

    parser.add_argument(
        "--pnode-id",
        type=int,
        help="For PJM LMP: Pricing node ID (optional, downloads all nodes if not specified)",
    )

    parser.add_argument(
        "--forecast-type",
        choices=["5min", "historical", "7day"],
        default="historical",
        help="For PJM Load Forecast: type of forecast",
    )

    parser.add_argument(
        "--renewable-type",
        choices=["solar", "wind"],
        help="For PJM Renewable: type of renewable generation",
    )

    parser.add_argument(
        "--as-type",
        choices=[
            "hourly",
            "5min",
            "reserve_market",
            "dam_cleared",
            "dam_offers",
            "sced_offers",
            "resource_capacity",
            "requirements",
            "plan",
            "dam_plan",
        ],
        help="For PJM Ancillary Services and ERCOT ancillary services: type of AS data",
    )

    parser.add_argument(
        "--anc-type",
        choices=["5min_reg", "hourly_reg", "5min_reserves", "hourly_reserves"],
        help="For ISO-NE Ancillary Services: type of AS data",
    )

    parser.add_argument(
        "--demand-type",
        choices=["5min", "hourly_da"],
        help="For ISO-NE Demand data: type of demand data",
    )

    parser.add_argument(
        "--location-id",
        type=int,
        help="For ISO-NE location ID: Needed for full day 5min data",
    )

    # BPA Transmission Paths (Flowgates/Interties)
    parser.add_argument(
        "--path-kind",
        choices=["flowgate", "intertie"],
        help="For BPA transmission_paths: whether the report is a Flowgate or Intertie",
    )
    parser.add_argument(
        "--path-id",
        help="For BPA transmission_paths: BPA ReportID (e.g., ColumbiaInjection, AC, BC, etc.)",
    )
    parser.add_argument(
        "--list-bpa-paths",
        action="store_true",
        help="List available BPA transmission path ReportIDs (scraped from BPA PathFileLocations page) and exit",
    )

    parser.add_argument(
        "--transmission-interface",
        default="ALL",
        help=(
            "For CAISO Transmission Interface Usage: transmission interface "
            "identifier, such as MALIN500_ISL; default: ALL"
        ),
    )

    parser.add_argument(
        "--ti-direction",
        default="ALL",
        help=("For CAISO Transmission Interface Usage: interface direction; " "default: ALL"),
    )

    parser.add_argument(
        "--include-solar",
        action="store_true",
        help="Include solar data with weather download",
    )

    parser.add_argument(
        "--list-stations",
        action="store_true",
        help="List available weather stations for the given --state and date range, then exit",
    )

    parser.add_argument(
        "--station",
        help="Station name to select (partial match, case-insensitive). Use --list-stations first to see options.",
    )

    parser.add_argument(
        "--settlement-point",
        help=(
            "For ERCOT SCED/RTD LMPs: settlement point to filter by "
            "(e.g., HB_NORTH). Downloads all points if not specified."
        ),
    )

    parser.add_argument(
        "--settlement-point-name",
        help=(
            "For ERCOT DAM Settlement Point Prices (--lmp-type dam_settlement_point): "
            "settlement point name to filter by (e.g., LZ_HOUSTON, HB_NORTH, LZ_SOUTH). "
            "Downloads all points if not specified."
        ),
    )

    parser.add_argument(
        "--settlement-point-type",
        choices=["LZ", "HB", "RN"],
        help=(
            "For ERCOT DAM Settlement Point Prices (--lmp-type dam_settlement_point): "
            "filter by settlement point type. LZ=Load Zone, HB=Hub, RN=Resource Node. "
            "Downloads all types if not specified."
        ),
    )

    parser.add_argument(
        "--service",
        help=(
            "For ERCOT ancillary services: service product code "
            "(e.g., REGUP, REGDN, NSPIN, ECRSM, RRSPFR). "
            "Not required for --as-type requirements/plan"
        ),
    )

    parser.add_argument(
        "--dr-type",
        choices=["load_resources", "ers"],
        default="load_resources",
        help=(
            "For ERCOT demand-response: type of DR data to download. "
            "load_resources=NP3-108 (available), ers=NP3-107 (limited availability)"
        ),
    )

    parser.add_argument(
        "--report-type-id",
        type=int,
        help=(
            "For ERCOT demand-response with --dr-type ers: MIS portal report type ID "
            "(optional, only needed if you have MIS portal access)"
        ),
    )

    parser.add_argument(
        "--trans-type",
        choices=["dc_ties", "binding_constraints"],
        default="dc_ties",
        help=(
            "For ERCOT transmission: type of transmission data to download. "
            "dc_ties=DC Tie Flows (NP6-626-CD), binding_constraints=SCED Binding Transmission Constraints (NP6-86-CD)"
        ),
    )

    parser.add_argument(
        "--ops-type",
        choices=["lambda", "load_vs_forecast", "dam_60d_prices"],
        default="lambda",
        help=(
            "For ERCOT system-operations: type of system operations data to download. "
            "lambda=Actual System Lambda, load_vs_forecast=Load vs Forecast, dam_60d_prices=60-day DAM Settlement Point Prices"
        ),
    )

    parser.add_argument(
        "--interactive",
        action="store_true",
        default=False,
        help="Run in interactive mode (default if no args provided)",
    )

    parser.add_argument(
        "--config",
        type=Path,
        help="Path to configuration file",
    )

    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose logging",
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Setup directories
    setup_directories()

    # If no arguments provided, run in interactive mode
    if len(sys.argv) == 1 or args.interactive:
        from lib.interactive import run_interactive_mode

        run_interactive_mode()
        return

    # Validate required arguments for command-line mode
    if args.data_type == "weather":
        if not args.state or not args.start or not args.duration:
            parser.error("Weather data requires --state, --start, and --duration")
        sys.exit(0 if handle_weather(args) else 1)

    if not args.iso:
        parser.error("--iso is required (or use --interactive mode)")

    if not args.data_type:
        parser.error("--data-type is required")

    # Some actions are informational and don't require a date range (e.g., BPA path listing)
    needs_date_range = not (
        args.iso == "bpa"
        and args.data_type == "transmission_paths"
        and getattr(args, "list_bpa_paths", False)
    )

    if needs_date_range and (not args.start or not args.duration):
        parser.error("--start and --duration are required")

    # Route to appropriate handler
    handlers = {
        "caiso": handle_caiso,
        "miso": handle_miso,
        "nyiso": handle_nyiso,
        "bpa": handle_bpa,
        "spp": handle_spp,
        "pjm": handle_pjm,
        "isone": handle_isone,
        "ercot": handle_ercot,
    }

    handler = handlers.get(args.iso)
    if handler:
        success = handler(args)
        sys.exit(0 if success else 1)
    else:
        logger.error(f"Unknown ISO: {args.iso}")
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("\nOperation cancelled by user")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Error: {e}", exc_info=True)
        sys.exit(1)
