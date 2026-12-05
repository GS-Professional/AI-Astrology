"""Discover specialist registry entries and validate explicit agent requests."""
from tools.snapshot_browser import escape, resolve

# Conservative agent-side domains. These are input constraints, not
# certification of the corresponding upstream mathematical conventions.
INTEGER_OPTIONS = {
    "narayana_depth": (1, 6, ("narayana",)),
    "annual_year": (1, 600, ("tajaka", "tajaka_deep")),
    "tajaka_month": (1, 12, ("tajaka_deep",)),
    "arudha_base": (0, 2, ("arudhas",)),
    "dasha_year_duration": (1, 8, ("dasha", "fine_dasha")),
    "entry_charts": (0, 100, ("dasha",)),
}
BOOLEAN_OPTIONS = {
    "transit_conjunctions": ("transits",),
    "transit_no_events": ("transits",),
}
DASHA_SECTIONS = ("all_dashas", "dasha_decoded", "running_dashas")


def registry(dashas, factors, standard, strength, festivals):
    entries = []
    for name, module, function, lord_type in dashas:
        entries.append({"id":"dasha."+name, "family":"dasha", "module":module,
                        "function":function, "lord_type":lord_type,
                        "pointers":["/"+s+"/"+escape(name) for s in DASHA_SECTIONS],
                        "selector":"--dasha-systems", "selection":name})
    for factor in sorted(set(factors)):
        entries.append({"id":f"varga.D{factor}", "family":"varga",
                        "scheme":"standard_registry" if factor in standard else "experimental_generic",
                        "pointers":[f"/vargas_all/D{factor}",f"/vargas/D{factor}"],
                        "selector":"--varga-factors", "selection":factor})
    for name, function in strength:
        entries.append({"id":"strength."+name, "family":"strength",
                        "function":function,"pointers":["/strength_full/"+escape(name)]})
    for name in festivals:
        entries.append({"id":"festival."+name, "family":"festival","function":name,
                        "pointers":[], "section_pointer":"/vratha",
                        "coverage":"individual_output_path_not_audited"})
    for entry in entries:
        entry["numerical_validation"] = "not_certified_by_catalog"
    return entries


def add_options(parser):
    for name in INTEGER_OPTIONS:
        parser.add_argument("--"+name.replace("_","-"), type=int)
    for name in BOOLEAN_OPTIONS:
        parser.add_argument("--"+name.replace("_","-"), action="store_true")
    parser.add_argument("--varga-factors", nargs="+", type=int)
    parser.add_argument("--dasha-systems", nargs="+")
    parser.add_argument("--varga-division", type=int)
    parser.add_argument("--asta-udaya", nargs=2, metavar=("START","END"))


def validate_selection(factors, systems, *, registered_factors, registered_systems, sections):
    sections = set(sections)
    if factors is not None:
        if "vargas_all" not in sections or not factors or not set(factors) <= set(registered_factors):
            raise ValueError("varga selection requires vargas_all and registered factors.")
    if systems is not None:
        if not sections.intersection(DASHA_SECTIONS) or not systems or not set(systems) <= set(registered_systems):
            raise ValueError("Dasha selection requires a Dasha catalog section and registered systems.")
    return (sorted(set(factors)) if factors is not None else None,
            sorted(set(systems)) if systems is not None else None)


def flags(args, sections, entries):
    sections = set(sections)
    valid_factors = {r["selection"] for r in entries if r["family"]=="varga"}
    valid_systems = {r["selection"] for r in entries if r["family"]=="dasha"}
    factors, systems = validate_selection(args.varga_factors, args.dasha_systems,
                                           registered_factors=valid_factors, registered_systems=valid_systems,
                                           sections=sections)
    result = []
    if factors is not None:
        result += ["--varga-factors", ",".join(map(str,factors))]
    if systems is not None:
        result += ["--dasha-systems", ",".join(systems)]
    for name,(lo,hi,owners) in INTEGER_OPTIONS.items():
        value = getattr(args,name,None)
        if value is not None:
            if not sections.intersection(owners) or not lo <= value <= hi:
                raise ValueError(f"Invalid or irrelevant {name}: use {lo}..{hi} with {owners}.")
            result += ["--"+name.replace("_","-"),str(value)]
    for name,owners in BOOLEAN_OPTIONS.items():
        if getattr(args,name,False):
            if not sections.intersection(owners):
                raise ValueError(f"Irrelevant {name}: requires {owners}.")
            result.append("--"+name.replace("_","-"))
    division = args.varga_division
    if division is not None:
        if "varga_transits" not in sections or division not in valid_factors:
            raise ValueError("varga-division requires varga_transits and a registered factor.")
        result += ["--varga-division",str(division)]
    return result


def snapshot_routes(doc, entries):
    """Report each representation independently; a raw Dasha does not prove a decoded one."""
    selection = doc.get("__computation__") or {}
    requested = selection.get("requested_outputs")
    requested = set(requested) if isinstance(requested,list) else None
    results = []
    for entry in entries:
        routes = []
        for pointer in entry["pointers"]:
            section = pointer.split("/")[1]
            selected = None if requested is None else section in requested
            if selected and section=="vargas_all" and isinstance(selection.get("varga_factors"),list):
                selected = entry.get("selection") in selection["varga_factors"]
            if selected and section in DASHA_SECTIONS and isinstance(selection.get("dasha_systems"),list):
                selected = entry.get("selection") in selection["dasha_systems"]
            if selected and section=="vargas":
                selected = entry.get("selection") in (2,3,7,9,10,12)
            try:
                value = resolve(doc,pointer)
            except ValueError:
                state = "requested_but_missing" if selected else "not_requested" if selected is False else "not_in_snapshot"
            else:
                if isinstance(value,dict) and "__error__" in value:
                    state = "error"
                elif isinstance(value,dict) and isinstance(value.get("status"),str) and entry["family"]=="dasha":
                    state = value["status"]
                elif value is None:
                    state = "null"
                elif isinstance(value,(dict,list)) and not value:
                    state = "empty"
                else:
                    state = "stored"
            routes.append({"pointer":pointer,"requested":selected,"state":state})
        results.append({**entry,"routes":routes})
    return results
