/** @odoo-module */

import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";

// Sergio, 23/12/2026. Venta al público, tres precios:
//   nivel 0 · precio de lista: cualquier medio de pago.
//   nivel 1 · lista de efectivo (10 % menos): paga todo en efectivo, o compra grande con
//             otro medio.
//   nivel 2 · lista de compra grande (otro 10 %): compra grande pagada toda en efectivo.
// El cajero elige el precio con el botón de la pantalla de productos; al cobrar, la caja
// pasa sola a efectivo si paga todo en efectivo y nunca deja un precio mejor que el que
// corresponde a la forma de pago y al monto. Las ventas con otra lista (mayorista, empresa)
// no se tocan.

function listas(order) {
    const config = order?.config;
    const niveles = [config?.cristal_lista_publico_id, config?.cristal_lista_efectivo_id];
    if (!niveles[0] || !niveles[1] || niveles[0].id === niveles[1].id) {
        return null;
    }
    const grande = config.cristal_lista_grande_id;
    if (grande && !niveles.some((l) => l.id === grande.id)) {
        niveles.push(grande);
    }
    return niveles;
}

function nivelActual(order) {
    const niveles = listas(order);
    if (!niveles || !order.pricelist_id) {
        return -1;
    }
    return niveles.findIndex((l) => l.id === order.pricelist_id.id);
}

// Total de la venta a precio de lista (con IVA), para saber si es compra grande.
function totalPrecioLista(order, publico) {
    let total = 0;
    for (const line of order.lines) {
        const qty = line.get_quantity();
        let unit = null;
        if (line.price_type === "original" && !line.combo_parent_id) {
            try {
                unit = line.product_id.get_price(publico, qty, line.get_price_extra());
            } catch {
                unit = null;
            }
        }
        total += unit === null ? line.get_price_with_tax() : unit * qty;
    }
    return total;
}

function esCompraGrande(order) {
    const niveles = listas(order);
    const minimo = order.config.cristal_compra_grande || 0;
    return !!niveles && minimo > 0 && totalPrecioLista(order, niveles[0]) >= minimo;
}

// Nivel que corresponde con estos medios de pago; -1 = no hay que tocar la venta.
function nivelQueCorresponde(order, metodos) {
    const niveles = listas(order);
    if (!niveles || nivelActual(order) < 0) {
        return -1;
    }
    if (order.lines.some((line) => line.refunded_orderline_id)) {
        return -1; // devoluciones: con la lista que traen
    }
    const tope = niveles.length - 1;
    const grande = esCompraGrande(order);
    let deseado = Math.min(order.uiState?.cristalNivel || 0, tope);
    let permitido;
    if (!metodos.length) {
        // Todavía no se sabe cómo paga: vale lo que eligió el cajero; la lista de compra
        // grande, solo si el monto llega.
        permitido = grande ? tope : 1;
    } else if (metodos.every((m) => m?.type === "cash")) {
        deseado = Math.max(deseado, 1); // efectivo: pasa sola a la lista de efectivo
        permitido = grande ? tope : 1;
    } else {
        permitido = grande ? 1 : 0;
    }
    return Math.min(deseado, permitido);
}

function metodosDe(order) {
    return order.payment_ids.map((p) => p.payment_method_id);
}

// Cambia la lista si hace falta. Devuelve true si la cambió.
function ajustarLista(order, metodos) {
    const nivel = nivelQueCorresponde(order, metodos);
    if (nivel < 0 || nivel === nivelActual(order)) {
        return false;
    }
    order.set_pricelist(listas(order)[nivel]);
    return true;
}

patch(PosOrder.prototype, {
    // Un cliente que tiene cargada la lista de efectivo o la de compra grande arranca igual
    // con el precio de lista: el precio se define al preguntarle cómo paga.
    updatePricelistAndFiscalPosition(newPartner) {
        super.updatePricelistAndFiscalPosition(...arguments);
        if (nivelActual(this) >= 0) {
            ajustarLista(this, metodosDe(this));
        }
    },
});

// Botón en la pantalla de productos: muestra el precio que se está aplicando y con cada
// toque pasa al siguiente (lista → efectivo → compra grande → lista). El cliente lo ve en
// su pantalla antes de pagar.
patch(ControlButtons.prototype, {
    get cristalNivel() {
        return nivelActual(this.currentOrder);
    },
    get cristalEtiqueta() {
        return [_t("Precio de lista"), _t("Efectivo: 10 % menos"), _t("Compra grande en efectivo")][
            this.cristalNivel
        ];
    },
    cristalClickPrecio() {
        const order = this.currentOrder;
        const niveles = listas(order);
        const actual = nivelActual(order);
        if (!niveles || actual < 0) {
            return;
        }
        let pedido = (actual + 1) % niveles.length;
        if (pedido === 2 && !esCompraGrande(order)) {
            this.notification.add(
                _t("La lista de compra grande es para ventas desde $ %s.", order.config.cristal_compra_grande || 0),
                { type: "warning" }
            );
            pedido = 0;
        }
        order.uiState.cristalNivel = pedido;
        ajustarLista(order, metodosDe(order));
    },
});

patch(PaymentScreen.prototype, {
    cristalAvisar(order) {
        const textos = [
            _t("Queda el precio de lista."),
            _t("Se aplicó el precio de efectivo (10 % menos)."),
            _t("Se aplicó el precio de compra grande en efectivo."),
        ];
        const nivel = nivelActual(order);
        this.notification.add(textos[nivel], { type: nivel ? "success" : "warning" });
    },

    cristalUnPagoAlTotal(order) {
        // Con un solo pago cargado, se lleva al total nuevo.
        if (order.payment_ids.length === 1) {
            const line = order.payment_ids[0];
            line.set_amount(0);
            line.set_amount(order.get_due());
        }
    },

    async addNewPaymentLine(paymentMethod) {
        const order = this.currentOrder;
        // Se decide ANTES de agregar el pago: el importe del pago sale ya con el precio que
        // corresponde.
        if (ajustarLista(order, [...metodosDe(order), paymentMethod])) {
            this.cristalAvisar(order);
        }
        return await super.addNewPaymentLine(...arguments);
    },

    deletePaymentLine(uuid) {
        const res = super.deletePaymentLine(...arguments);
        const order = this.currentOrder;
        if (ajustarLista(order, metodosDe(order))) {
            this.cristalUnPagoAlTotal(order);
            this.cristalAvisar(order);
        }
        return res;
    },

    async validateOrder(isForceValidate) {
        const order = this.currentOrder;
        // Última barrera: no se confirma una venta con un precio mejor que el que
        // corresponde. Si hubo que cambiar la lista, se frena para revisar el importe.
        const pagos = order.payment_ids.filter((p) => p.get_amount() !== 0);
        if (pagos.length && ajustarLista(order, pagos.map((p) => p.payment_method_id))) {
            this.cristalUnPagoAlTotal(order);
            this.cristalAvisar(order);
            return;
        }
        return await super.validateOrder(...arguments);
    },
});
