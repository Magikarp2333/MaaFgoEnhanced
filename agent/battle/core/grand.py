"""Class-specific Grand priorities, expressed with the same rules as user rows."""
from .tactics import require


def outgoing_slot(pool, grand, order=None):
    faces = [c for c in pool if not c.np]
    require(len(faces) == 5 and all(c.slot for c in faces), "自动换人需要五张已确认归属的牌")
    protected = {grand["main"], grand.get("second")}
    counts = {slot: 0 for slot in (1, 2, 3) if not order or order[slot-1] not in protected}
    for c in faces:
        if c.member in protected:
            counts.pop(c.slot, None)
        else:
            counts[c.slot] += 1
    require(counts, "没有可换下的成员")
    return max(counts, key=counts.get)


def class_rows(grand):
    cls = grand["class"]
    main, second = ({"role": r, "kind": "np"} for r in ("main", "second"))
    colors = "AQB" if cls == "lancer" else "BAQ"
    face = [{"role": role, "color": color} for role in ("main", "second") for color in colors]
    face += [{"color": color} for color in colors] + [{}]
    any_card = [{"kind": "any", "role": role} for role in ("main", "second")] + [{"kind": "any"}]
    first_face = [{"role": "main", "color": color} for color in colors]
    rows = []

    def add(a, b, c, chain="any", **other):
        rows.append({"slots": [x if isinstance(x, list) else [x] for x in (a, b, c)], "chain": chain, **other})

    if cls == "lancer":
        for chain in ("BAQ", "same", "any"):
            add(second, main, face, chain)
        for np in (main, second):
            add(np, face, face)
        add(face, face, face)
    elif cls in ("saber", "berserker"):
        for np in (main, second):
            role = np["role"]
            if cls == "saber":
                add({"role": role}, {"role": role}, np, "BAQ")
                add(*({"role": role, "color": color} for color in "BAQ"))
            else:
                add(face, [second, *face] if np == main else face, np, "same")
            if np == main:
                add(any_card, [second, *any_card] if cls == "berserker" else any_card, main)
        for np in (main, second):
            add(any_card, any_card, any_card, "same", include=[{"role": np["role"], "kind": "any"}],
                exclude=[np] if cls == "berserker" else [])
        if cls == "berserker":
            add(*({"color": color, "kind": "any"} for color in "BAQ"), include=[{"role": "grand", "kind": "any"}])
        add(any_card, any_card, any_card)
    else:
        for group in ((main, second, face), (main, first_face, first_face),
                      (main, face, face), (second, face, face), (face, face, face)):
            for chain in ("same", "BAQ", "any"):
                add(*group, chain)
    return rows
