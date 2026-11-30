from . import models

# Quién ve el tablero al instalar: Sergio (2) y Joaco (18). Después se maneja desde
# Ajustes → Usuarios → grupo "Tablero de ganancia".
INITIAL_USER_IDS = (2, 18)


def post_init_hook(env):
    group = env.ref('cristal_tablero.group_cristal_tablero', raise_if_not_found=False)
    if not group:
        return
    users = env['res.users'].sudo().browse(INITIAL_USER_IDS).exists()
    if users:
        group.sudo().write({'users': [(4, u.id) for u in users]})
