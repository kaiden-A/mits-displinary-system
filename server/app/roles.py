GURU_BIASA = "guru_biasa"
GURU_DISIPLIN = "guru_disiplin"
KETUA_GURU_DISIPLIN = "ketua_guru_disiplin"
PENTADBIR = "pentadbir"
SUPER_ADMIN = "super_admin"
PENGAWAS = "pengawas"

STAFF_ROLES = frozenset(
    {GURU_BIASA, GURU_DISIPLIN, KETUA_GURU_DISIPLIN, PENTADBIR, SUPER_ADMIN}
)
MANAGER_ROLES = frozenset({GURU_DISIPLIN, KETUA_GURU_DISIPLIN, PENTADBIR, SUPER_ADMIN})
ADMIN_ROLES = frozenset({PENTADBIR, SUPER_ADMIN})

# Highest authority first: a user holding several roles is treated as the
# most senior one when a single role label is needed.
ROLE_PRIORITY = (
    SUPER_ADMIN,
    PENTADBIR,
    KETUA_GURU_DISIPLIN,
    GURU_DISIPLIN,
    GURU_BIASA,
    PENGAWAS,
)

MANAGER_ROLE_ORDER = (KETUA_GURU_DISIPLIN, GURU_DISIPLIN, PENTADBIR, SUPER_ADMIN)
ADMIN_ROLE_ORDER = (PENTADBIR, SUPER_ADMIN)
