"""Turn directory evidence into practical guidance for a city's services pages."""


def display(value):
    # Keep mixed-case names and acronyms as recorded by the school.
    return value.title() if value.isupper() and len(value) > 5 else value


def contact_example(schools, category):
    def priority(school):
        low, high = school.get("grade_low"), school.get("grade_high")
        if category == "college-career-planning":
            preferred = high == "12"
        elif category == "after-school-enrichment":
            preferred = low in {"pre-K", "kindergarten", "1"}
        else:
            preferred = school["sector"] == "Public"
        return (not preferred, not bool(school.get("street")), school["name"].casefold())

    return min(schools, key=priority) if schools else None


def support_copy(category, city, schools, colleges, nearby_schools):
    """Return text only: an inquiry a local family can act on, never a provider claim."""
    name = city["name"]
    if category == "college-career-planning" and colleges:
        campuses = sorted(colleges, key=lambda row: row["name"].casefold())
        first = campuses[0]["name"]
        if len(campuses) > 1:
            second = campuses[1]["name"]
            return (f"Building a college list close to {name}? {first} and {second} both list "
                    "local addresses. Before setting up visits, ask each admissions office where "
                    "your intended program meets and which classes a first-year student can take there.")
        return (f"{first} lists a campus address in {name}. If staying close to home matters, "
                "ask where your intended program meets, then check whether its earliest and "
                "latest classes fit the trip you can make.")

    campus = contact_example(schools, category)
    adjacent = [place["name"] for place in nearby_schools[:2]]
    if campus:
        school = display(campus["name"])
        street = display(campus.get("street") or "")
        address = f" at {street}" if street else ""
        district = display(campus.get("district") or "")
        if category == "tutoring":
            return (f"If your child attends {school} in {name}, ask their teacher which skill "
                    "to work on first. Take one recent assignment to a prospective tutor and "
                    "ask how the first session would build on what the class is doing.")
        if category == "iep-504-support":
            office = f"the {district} office" if district and district != school else "the school office"
            return (f"For a child enrolled at {school} in {name}, start by asking {office} who "
                    "coordinates support meetings for that campus. Bring one classroom example "
                    "and ask whom you can follow up with after the meeting.")
        if category == "therapy-wellness":
            return (f"Families at {school} in {name} can ask the school office whom to contact "
                    "about speech, occupational therapy or counseling during the school day. "
                    "If your child also sees someone outside school, ask how the two teams can "
                    "share goals with your permission.")
        if category == "after-school-enrichment":
            return (f"Planning pickup from {school}{address} in {name}? Give that exact campus "
                    "to the after-school program when you call. Ask where the handoff happens, "
                    "who supervises it and what changes on early-dismissal days.")
        if category == "college-career-planning":
            return (f"The K–12 directory includes {school} in {name}. If you're planning for "
                    "college or a trade program, ask your student's current school who can review "
                    "the courses taken so far and connect you with the next school or training site.")
        if category == "transportation-wraparound-help":
            return (f"A route inquiry for {school} in {name} should include the campus"
                    f"{address} and your pickup location. Ask the transportation office to confirm "
                    "the correct entrance, return trip and arrangements on schedule-change days.")

    localities = [name, *adjacent]
    search_area = ", ".join(localities[:-1]) + " and " + localities[-1] if adjacent else name
    prompts = {
        "tutoring": ("If you’re looking for tutoring around", "ask your child’s current teacher what a tutor should practice first. "
                     "Compare available session times against the round trip from home."),
        "iep-504-support": ("If your search for school support takes you through",
                            "start with the office of the school your child attends. Ask which staff member works with your family on meetings and written plans."),
        "therapy-wellness": ("When comparing student support options around",
                             "ask your school which services take place during class hours and which require a separate trip to an outside office."),
        "after-school-enrichment": ("For an after-school search around",
                                    "give programs the exact school and dismissal time. Ask which campuses they pick up from before paying a registration fee."),
        "college-career-planning": ("For a student exploring training or college from",
                                    "compare the trip to each campus with the hours of the specific program. Some courses may meet at a different teaching site."),
        "transportation-wraparound-help": ("When planning a school trip around",
                                           "start with the student's home address and confirmed campus. Ask separately about the morning route, after-school pickup and early-release days."),
    }
    start, guidance = prompts[category]
    return f"{start} {search_area}, {guidance}"
