/** @odoo-module */

import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";

// Sergio, 23/12/2026: al público se le cobra el precio de lista con cualquier medio de pago;
// si paga TODO en efectivo, la venta pasa sola a la lista de efectivo. Pago mixto = precio de
// lista. Una venta con otra lista (mayorista, empresa, compra grande) no se toca.

function listas(order) {
    const config = order?.config;
    const publico = config?.cristal_lista_publico_id;
    const efectivo = config?.cristal_lista_efectivo_id;
    if (!publico || !efectivo || publico.id === efectivo.id) {
        return null;
    }
    return { publico, efectivo };
}

// Lista que corresponde con estos medios de pago; null = no hay que tocar la venta.
function listaQueCorresponde(order, metodos) {
    const l = listas(order);
    const actual = order?.pricelist_id;
    if (!l || !actual || ![l.publico.id, l.efectivo.id].includes(actual.id)) {
        return null;
    }
    // Devoluciones y ventas sin importe: se dejan con la lista que traen.
    if (order.lines.some((line) => line.refunded_orderline_id)) {
        return null;
    }
    // Sin pagos cargados todavía vale lo que el cajero marcó con el botón «Paga en efectivo»
    // mientras arma la venta (el cliente ve ese precio en su pantalla).
    if (!metodos.length) {
        return order.uiState?.cristalPagaEfectivo ? l.efectivo : l.publico;
    }
    const todoEfectivo = metodos.every((m) => m?.type === "cash");
    return todoEfectivo ? l.efectivo : l.publico;
}

function metodosDe(order) {
    return order.payment_ids.map((p) => p.payment_method_id);
}

// Cambia la lista si hace falta. Devuelve true si la cambió.
function ajustarLista(order, metodos) {
    const destino = listaQueCorresponde(order, metodos);
    if (!destino || destino.id === order.pricelist_id.id) {
        return false;
    }
    order.set_pricelist(destino);
    return true;
}

patch(PosOrder.prototype, {
    // Un cliente que tiene cargada la lista de efectivo arranca igual con el precio de
    // lista: el precio de efectivo se define recién al cobrar.
    updatePricelistAndFiscalPosition(newPartner) {
        super.updatePricelistAndFiscalPosition(...arguments);
        const l = listas(this);
        if (l && [l.efectivo.id, l.publico.id].includes(this.pricelist_id?.id)) {
            ajustarLista(this, metodosDe(this));
        }
    },
});

// Botón en la pantalla de productos: el cajero pregunta cómo paga y lo marca antes de
// cobrar, así el precio (y la pantalla del cliente) ya muestran el de efectivo.
patch(ControlButtons.prototype, {
    get cristalMostrarEfectivo() {
        const order = this.currentOrder;
        const l = listas(order);
        return !!l && [l.publico.id, l.efectivo.id].includes(order.pricelist_id?.id);
    },
    get cristalEsEfectivo() {
        const order = this.currentOrder;
        const l = listas(order);
        return !!l && order.pricelist_id?.id === l.efectivo.id;
    },
    cristalClickEfectivo() {
        const order = this.currentOrder;
        const l = listas(order);
        if (!l) {
            return;
        }
        const pasaAEfectivo = order.pricelist_id?.id !== l.efectivo.id;
        order.uiState.cristalPagaEfectivo = pasaAEfectivo;
        // Si ya había pagos cargados, mandan los pagos.
        ajustarLista(order, metodosDe(order));
    },
});

patch(PaymentScreen.prototype, {
    cristalAvisar(order) {
        const l = listas(order);
        const esEfectivo = order.pricelist_id.id === l.efectivo.id;
        this.notification.add(
            esEfectivo
                ? _t("Paga en efectivo: se aplicó el precio de efectivo.")
                : _t("No es todo en efectivo: queda el precio de lista."),
            { type: esEfectivo ? "success" : "warning" }
        );
    },

    async addNewPaymentLine(paymentMethod) {
        const order = this.currentOrder;
        // Se decide ANTES de agregar el pago, así el importe del pago sale ya con el precio
        // que corresponde.
        const metodos = [...metodosDe(order), paymentMethod];
        if (listas(order)) {
            order.uiState.cristalPagaEfectivo = metodos.every((m) => m?.type === "cash");
        }
        const cambio = ajustarLista(order, metodos);
        if (cambio) {
            this.cristalAvisar(order);
        }
        return await super.addNewPaymentLine(...arguments);
    },

    deletePaymentLine(uuid) {
        const res = super.deletePaymentLine(...arguments);
        const order = this.currentOrder;
        if (ajustarLista(order, metodosDe(order))) {
            // Si quedó un solo pago, se lleva al total nuevo.
            if (order.payment_ids.length === 1) {
                const line = order.payment_ids[0];
                line.set_amount(0);
                line.set_amount(order.get_due());
            }
            this.cristalAvisar(order);
        }
        return res;
    },

    async validateOrder(isForceValidate) {
        const order = this.currentOrder;
        // Última barrera: no se confirma una venta con precio de efectivo cobrada con otro
        // medio, ni al revés. Si hubo que cambiar la lista, se frena para revisar el importe.
        const pagos = order.payment_ids.filter((p) => p.get_amount() !== 0);
        if (pagos.length && ajustarLista(order, pagos.map((p) => p.payment_method_id))) {
            if (order.payment_ids.length === 1) {
                const line = order.payment_ids[0];
                line.set_amount(0);
                line.set_amount(order.get_due());
            }
            this.cristalAvisar(order);
            return;
        }
        return await super.validateOrder(...arguments);
    },
});
