# -*- coding: utf-8 -*-

import re
import logging
import requests

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Documentación: https://developers.respond.io/docs/api/0759d02787ab3-list-the-contacts
# Endpoint correcto (v2, POST): https://api.respond.io/v2/contact/list
RESPOND_IO_CONTACT_LIST_URL = 'https://api.respond.io/v2/contact/list'


def _normalize_phone(phone):
    """Deja solo dígitos para comparar teléfonos."""
    if not phone or not isinstance(phone, str):
        return ''
    return re.sub(r'\D', '', phone)


def _normalize_email(email):
    """Email en minúsculas para comparar."""
    if not email or not isinstance(email, str):
        return ''
    return (email or '').strip().lower()


class ResPartner(models.Model):
    _inherit = 'res.partner'

    respond_io_contact_id = fields.Char(
        string='Respond.io Contact ID',
        index='btree_not_null',
        copy=False,
        help='ID del contacto en Respond.io (se rellena al sincronizar).',
    )

    def _get_respond_io_headers(self):
        token = self.env['ir.config_parameter'].sudo().get_param(
            'respond_integration.access_token'
        )
        if not token:
            raise UserError(_(
                'Configura el Access Token de Respond.io en '
                'Ajustes → General → Respond.io Access Token.'
            ))
        return {
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
        }

    @api.model
    def _fetch_respond_io_contacts(self):
        """
        Obtiene todos los contactos de Respond.io (con paginación).
        Devuelve lista de dict con: contactId/id, email(s), phone(s).
        """
        headers = self._get_respond_io_headers()
        all_contacts = []
        next_url = RESPOND_IO_CONTACT_LIST_URL
        body = {
            'search': '',
            'filter': {
                '$and': [],
            },
            # Usa tu zona horaria; aquí dejamos un valor por defecto genérico.
            'timezone': 'UTC',
        }

        while next_url:
            try:
                r = requests.post(next_url, headers=headers, json=body, timeout=30)
                r.raise_for_status()
                data = r.json()
            except requests.RequestException as e:
                _logger.exception('Respond.io API error: %s', e)
                raise UserError(_(
                    'Error al conectar con Respond.io: %s'
                ) % str(e)) from e
            except ValueError as e:
                _logger.exception('Respond.io invalid JSON: %s', e)
                raise UserError(_('Respuesta inválida de Respond.io.')) from e

            if not isinstance(data, dict):
                _logger.warning('Respond.io unexpected payload: %s', data)
                break

            raw_list = data.get('items') or []
            if not isinstance(raw_list, list):
                raw_list = []

            for c in raw_list:
                if not isinstance(c, dict):
                    continue
                # ID de contacto
                contact_id = c.get('id')
                if not contact_id:
                    continue
                email = c.get('email')
                phone = c.get('phone')
                first_name = (c.get('firstName') or '').strip()
                last_name = (c.get('lastName') or '').strip()
                emails = [email] if email else []
                phones = [phone] if phone else []
                all_contacts.append({
                    'contactId': str(contact_id),
                    'emails': [e for e in emails if e],
                    'phones': [_normalize_phone(p) for p in phones if p],
                    'first_name': first_name,
                    'last_name': last_name,
                })

            # Paginación: siguiente URL en data['pagination']['next']
            pagination = data.get('pagination') or {}
            next_url = pagination.get('next') or None

        return all_contacts

    @api.model
    def _sync_respond_io_contacts(self):
        """
        Compara contactos de Respond.io con res.partner por email o teléfono
        y asigna respond_io_contact_id donde coincidan.
        """
        contacts = self._fetch_respond_io_contacts()
        updated = 0
        for rec in contacts:
            contact_id = rec['contactId']
            emails_norm = [_normalize_email(e) for e in rec['emails']]
            phones_norm = [p for p in rec['phones'] if p]

            # Buscar partner por email (insensible a mayúsculas) o por teléfono (solo dígitos)
            partner = None
            for e in emails_norm:
                if not e:
                    continue
                partner = self.env['res.partner'].search([
                    ('email', 'ilike', e)
                ], limit=1)
                if partner:
                    break
            if not partner and phones_norm:
                for p in phones_norm:
                    if not p or len(p) < 6:
                        continue
                    # En Odoo el teléfono puede tener espacios/guiones; buscamos por coincidencia de dígitos
                    partner = self.env['res.partner'].search([
                        '|',
                        ('phone', 'ilike', '%' + p + '%'),
                        ('mobile', 'ilike', '%' + p + '%'),
                    ], limit=1)
                    if partner:
                        break

            # Si encontramos partner, solo actualizamos el ID.
            if partner:
                if partner.respond_io_contact_id != contact_id:
                    partner.respond_io_contact_id = contact_id
                    updated += 1
                continue

            # Si no existe en Odoo, lo creamos con los datos básicos disponibles.
            vals = {
                'respond_io_contact_id': contact_id,
            }
            # Usamos email y teléfono directos de Respond.io (no normalizados)
            original_emails = rec['emails']
            original_phones = rec['phones']
            if original_emails:
                vals['email'] = original_emails[0]
            if original_phones:
                # Guardamos el teléfono en mobile por defecto
                vals['mobile'] = original_phones[0]

            # Nombre obligatorio en Odoo:
            # 1) firstName + lastName de Respond.io,
            # 2) email,
            # 3) teléfono,
            # 4) fallback con el ID de Respond.io.
            first_name = (rec.get('first_name') or '').strip()
            last_name = (rec.get('last_name') or '').strip()
            full_name = (first_name + ' ' + last_name).strip()
            name = None
            email_for_name = vals.get('email')
            mobile_for_name = vals.get('mobile')
            if full_name:
                name = full_name
            elif email_for_name:
                name = email_for_name
            elif mobile_for_name:
                name = mobile_for_name
            else:
                name = f'Respond.io {contact_id}'
            vals['name'] = name

            self.env['res.partner'].create(vals)
            updated += 1

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Sincronización Respond.io'),
                'message': _(
                    'Se procesaron %(total)s contactos; %(updated)s contactos de Odoo actualizados con ID de Respond.io.'
                ) % {'total': len(contacts), 'updated': updated},
                'type': 'success',
                'sticky': False,
            },
        }
