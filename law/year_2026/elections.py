"""2026 resident filing elections.
audit_hash: sha256:ee8acd06fac668422e005b870f9dcb56031b7eb940e12c1d410cb3354d44af61
"""
PEOPLE = ("citizen", "spouse")
ELECTIONS = ("tax_year", "german_return", "us_return", "spouse_status", "niit_joint_election",
             "scope_reviewed", "full_year_abroad", "joint_assessment_eligible", "foreign_custody_confirmed")


def validate_elections(e):
    # EStG §§25,26,26a,26b. IRC §§1,6013(g),1411 and 26 CFR §1.1411-2.
    de, federal, spouse = e["german_return"], e["us_return"], e["spouse_status"]
    if (type(e["tax_year"]) is not int or e["tax_year"] != 2026 or e["scope_reviewed"] is not True
            or e["full_year_abroad"] is not True or type(e["niit_joint_election"]) is not bool):
        raise ValueError("Confirm 2026 scope and full-year German residence")
    single = spouse == "none"
    if e["foreign_custody_confirmed"] is not True:
        raise ValueError("Confirm foreign custody without German withholding for detailed stock and fund lots")
    validate_status(e, de, federal, spouse, single)


def validate_status(e, de, federal, spouse, single):
    # EStG §§26a–26b and IRC §§6013(g),1411.
    if single:
        if de != "single" or federal != "single" or e["joint_assessment_eligible"] is not False:
            raise ValueError("Single status requires one unmarried filer in both countries")
    elif (spouse not in ("us", "nra", "nra_election", "continuing_election")
          or de not in ("married_joint", "married_separate") or federal not in ("mfj", "mfs")
          or e["joint_assessment_eligible"] is not True):
        raise ValueError("Check married elections and German eligibility")
    if (spouse == "nra" and federal != "mfs") or (spouse == "nra_election" and federal != "mfj"):
        raise ValueError("First-year §6013(g) requires joint filing. Unelected NRA requires MFS")
    if e["niit_joint_election"] and not (spouse in ("nra_election", "continuing_election") and federal == "mfj"):
        raise ValueError("Separate NIIT election requires a joint return with an elected spouse")


def groups(e):
    validate_elections(e)
    de, federal, spouse = e["german_return"], e["us_return"], e["spouse_status"]
    single = spouse == "none"
    residents = PEOPLE[:1] if single else PEOPLE
    filers = PEOPLE[:1] if spouse == "nra" else residents

    def partition(people, joint):
        return {"joint": people} if joint else {name: (name,) for name in people}

    return partition(residents, de == "married_joint"), partition(filers, federal == "mfj")
