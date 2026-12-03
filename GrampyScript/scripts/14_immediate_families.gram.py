# Immediate Families
"""
From the Families view: the families next to the active family -- the
children's own families, the parents' other families, and the families
the parents grew up in. Right-click a row and choose Make Active to move
to that family. Written with db.get_raw_..._data() and get_selected(), so
the same script also runs as a Gramplet in Gramps Connect.
"""

family = get_selected()
parents = [db.get_raw_person_data(h)
           for h in (family.father_handle, family.mother_handle) if h]
children = [db.get_raw_person_data(ref.ref) for ref in family.child_ref_list]

# the families in which any of the children is a parent
for person in children:
    for h in person.family_list:
        row(db.get_raw_family_data(h))

# any other families in which either parent is a parent
for person in parents:
    for h in person.family_list:
        if h != family.handle:
            row(db.get_raw_family_data(h))

# the families in which either parent is a child
for person in parents:
    for h in person.parent_family_list:
        row(db.get_raw_family_data(h))
