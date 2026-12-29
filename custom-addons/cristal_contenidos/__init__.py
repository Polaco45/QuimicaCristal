from . import controllers, models

# Quién lo ve al instalar: Sergio (2) y Joaco (18). Después, Ajustes → Usuarios.
INITIAL_USER_IDS = (2, 18)


def post_init_hook(env):
    group = env.ref('cristal_contenidos.group_contenidos', raise_if_not_found=False)
    users = env['res.users'].sudo().browse(INITIAL_USER_IDS).exists()
    if group and users:
        group.sudo().write({'users': [(4, u.id) for u in users]})
