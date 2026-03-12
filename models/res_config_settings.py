# -*- coding: utf-8 -*-

from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    respond_io_access_token = fields.Char(
        string='Respond.io Access Token',
        config_parameter='respond_integration.access_token',
    )

    def action_sync_respond_io_contacts(self):
        """Sincroniza contactos de Respond.io con Odoo (empareja por email/teléfono)."""
        self.ensure_one()
        return self.env['res.partner']._sync_respond_io_contacts()
