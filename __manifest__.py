# -*- coding: utf-8 -*-
{
    'name': 'Respond.io Integration',
    'version': '17.0.1.0',
    'summary': 'Integración con Respond.io: token, ID en contactos y sincronización por email/teléfono',
    'author': 'rhodetech',
    'sequence': -100,
    'description': """
        Configura el Access Token de Respond.io en Ajustes.
        Añade el campo Respond.io Contact ID a contactos (res.partner).
        Sincroniza contactos: compara la lista de Respond.io con Odoo por email o teléfono
        y asigna el ID de Respond.io a los contactos que coincidan.
        API: https://developers.respond.io/docs/api/0759d02787ab3-list-the-contacts
    """,
    'category': 'Productivity',
    'website': 'https://www.yourcompany.com',
    'depends': ['base'],
    'external_dependencies': {'python': ['requests']},
    'data': [
        'views/res_config_settings_views.xml',
        'views/res_partner_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
