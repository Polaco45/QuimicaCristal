/** @odoo-module */

import { Component, onMounted, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { usePos } from "@point_of_sale/app/store/pos_hook";

const POLL_MS = 2000;
const SIGNED_PAUSE_MS = 1800;

// Ventana "Retiro a cuenta corriente": pide quién retira, crea el retiro en el servidor,
// muestra el QR (acá y en la pantalla del cliente) y espera la firma desde el celular.
// Devuelve (getPayload) { ok: true } para seguir validando, o nada si se cancela.
export class CristalRetiroDialog extends Component {
    static template = "cristal_pos_retiro.RetiroDialog";
    static components = { Dialog };
    static props = {
        order: Object,
        getPayload: Function,
        close: Function,
    };

    setup() {
        this.pos = usePos();
        this.nameRef = useRef("name");
        const saved = this.order.uiState.cristalRetiro || {};
        this.state = useState({
            step: "form", // form | qr | signed
            name: this.order.cristal_retiro_name || saved.name || "",
            dni: this.order.cristal_retiro_dni || saved.dni || "",
            phone: this.order.cristal_retiro_phone || saved.phone || "",
            suggestions: [],
            error: "",
            busy: false,
            retiro: null,
            offline: false,
        });
        this.timer = null;
        onWillStart(async () => {
            try {
                this.state.suggestions = await this.pos.data.call(
                    "cristal.pos.retiro",
                    "cristal_retiro_suggestions",
                    [this.order.get_partner()?.id]
                );
            } catch {
                this.state.suggestions = [];
            }
        });
        onMounted(() => this.nameRef.el?.focus());
        onWillUnmount(() => {
            this.stopPolling();
            this.setDisplay(null);
        });
    }

    get order() {
        return this.props.order;
    }

    get partnerName() {
        const p = this.order.get_partner();
        return p ? p.name : "";
    }

    get amountStr() {
        return this.env.utils.formatCurrency(this.order.get_total_with_tax());
    }

    pick(s) {
        this.state.name = s.name || "";
        this.state.dni = s.dni || "";
        this.state.phone = s.phone || "";
        this.state.error = "";
    }

    saveOnOrder() {
        // Viaja con el ticket: si no hay conexión, el servidor arma el retiro al sincronizar.
        this.order.cristal_retiro_name = this.state.name.trim();
        this.order.cristal_retiro_dni = this.state.dni.trim();
        this.order.cristal_retiro_phone = this.state.phone.trim();
        this.order.uiState.cristalRetiro = {
            name: this.order.cristal_retiro_name,
            dni: this.order.cristal_retiro_dni,
            phone: this.order.cristal_retiro_phone,
        };
    }

    linesPayload() {
        return this.order.get_orderlines().map((l) => ({
            qty: l.get_quantity(),
            name: l.get_full_product_name(),
            total: l.get_price_with_tax(),
            total_str: this.env.utils.formatCurrency(l.get_price_with_tax()),
        }));
    }

    async send() {
        const name = this.state.name.trim();
        if (name.split(/\s+/).length < 2) {
            this.state.error = _t("Poné nombre y apellido de quien retira.");
            return;
        }
        if (!/^\d{7,8}$/.test(this.state.dni.replace(/\D/g, ""))) {
            this.state.error = _t("El DNI tiene que tener 7 u 8 números.");
            return;
        }
        if (this.state.phone.replace(/\D/g, "").length < 10) {
            this.state.error = _t("Poné el celular con característica (ej. 358 4123456).");
            return;
        }
        this.state.error = "";
        this.saveOnOrder();
        this.state.busy = true;
        try {
            const res = await this.pos.data.call("cristal.pos.retiro", "cristal_retiro_create", [
                {
                    order_uuid: this.order.uuid,
                    partner_id: this.order.get_partner()?.id,
                    name,
                    dni: this.state.dni.trim(),
                    phone: this.state.phone.trim(),
                    amount: this.order.get_total_with_tax(),
                    lines: this.linesPayload(),
                    config_id: this.pos.config.id,
                },
            ]);
            if (res.error) {
                this.state.error = res.error;
                return;
            }
            this.state.retiro = res;
            if (res.state === "signed") {
                this.onSigned();
                return;
            }
            this.state.step = "qr";
            this.setDisplay({
                state: "pending",
                qr: res.qr,
                empresa: res.empresa,
                amount: res.amount,
                name: res.person_name,
            });
            this.startPolling();
        } catch (error) {
            console.warn("Retiro a cuenta corriente:", error);
            this.state.offline = true;
            this.state.error = _t(
                "Sin conexión: no se pudo generar el QR. Los datos quedan en el ticket y el retiro queda pendiente de firma para mandarle el link después."
            );
        } finally {
            this.state.busy = false;
        }
    }

    // ---- pantalla del cliente
    setDisplay(data) {
        this.order.uiState.cristalRetiroDisplay = data;
    }

    // ---- espera de la firma
    startPolling() {
        this.stopPolling();
        this.timer = setInterval(() => this.poll(), POLL_MS);
    }

    stopPolling() {
        if (this.timer) {
            clearInterval(this.timer);
            this.timer = null;
        }
    }

    async poll() {
        if (!this.state.retiro) {
            return;
        }
        try {
            const res = await this.pos.data.call("cristal.pos.retiro", "cristal_retiro_state", [
                this.state.retiro.id,
            ]);
            if (res.state === "signed") {
                this.onSigned();
            }
        } catch {
            // sin conexión momentánea: se reintenta en el próximo ciclo
        }
    }

    onSigned() {
        this.stopPolling();
        this.state.step = "signed";
        this.order.uiState.cristalRetiroOk = true;
        this.order.uiState.cristalRetiroSigned = true;
        this.setDisplay({ state: "signed", name: this.state.name.trim() });
        setTimeout(() => this.finish(), SIGNED_PAUSE_MS);
    }

    finish() {
        this.setDisplay(null);
        this.props.getPayload({ ok: true });
        this.props.close();
    }

    // ---- botones
    openWhatsapp() {
        if (this.state.retiro?.wa_link) {
            window.open(this.state.retiro.wa_link, "_blank");
        }
    }

    signHere() {
        if (this.state.retiro?.url_caja) {
            window.open(this.state.retiro.url_caja, "_blank");
        }
    }

    async continueWithoutWaiting() {
        this.stopPolling();
        this.order.uiState.cristalRetiroOk = true;
        if (this.state.retiro) {
            try {
                await this.pos.data.call("cristal.pos.retiro", "cristal_retiro_no_wait", [
                    this.state.retiro.id,
                ]);
            } catch {
                // no importa: igual queda pendiente
            }
        }
        this.finish();
    }

    cancel() {
        this.props.close();
    }
}
