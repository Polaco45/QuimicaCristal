/** @odoo-module */

import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";

// Sergio, 28 y 29/12/2026. Un solo precio de lista para todos; el descuento sale de la
// tipo de pago: cada medio de pago de la caja tiene su porcentaje (efectivo 10,
// transferencia 5, el resto 0, cuenta de cliente 0). Si se cobra con varios medios, cada
// parte lleva su descuento. Los clientes con una lista marcada «sin descuento por tipo de
// pago» (L1 y L2) pagan siempre lo mismo.
// El cajero puede adelantar el precio con el botón de la pantalla de productos, para
// decírselo al cliente; al cobrar manda el medio de pago elegido.
// No pisa un descuento puesto a mano en un renglón.

function porcentajes(order) {
    const vistos = new Set([0]);
    for (const metodo of order?.config?.payment_method_ids || []) {
        if (metodo?.cristal_desc_pago > 0) {
            vistos.add(metodo.cristal_desc_pago);
        }
    }
    return [...vistos].sort((a, b) => a - b);
}

function hayDescPago(order) {
    return !!order && porcentajes(order).length > 1;
}

function lineasConDescPago(order) {
    return order.lines.filter(
        (line) => !line.is_reward_line && !line.refunded_orderline_id && line.get_quantity() > 0
    );
}

// Porcentaje que este módulo tiene puesto ahora en la venta.
function aplicado(order) {
    if (order.uiState && order.uiState.cristalAplicado !== undefined) {
        return order.uiState.cristalAplicado;
    }
    // Venta recuperada después de recargar la caja: si todos los renglones tienen el mismo
    // descuento y es uno de los de forma de pago, es el nuestro.
    const lineas = lineasConDescPago(order);
    const descuentos = new Set(lineas.map((line) => line.get_discount()));
    if (descuentos.size === 1) {
        const unico = [...descuentos][0];
        if (porcentajes(order).includes(unico)) {
            return unico;
        }
    }
    return 0;
}

function pctDe(metodo) {
    return metodo?.cristal_desc_pago || 0;
}

// Total a precio de lista de los renglones que llevan el descuento (base) y total de los
// que no lo llevan (resto: descuento a mano, premios).
function totales(order) {
    const antes = aplicado(order);
    const conDesc = new Set(lineasConDescPago(order));
    let base = 0;
    let resto = 0;
    for (const line of order.lines) {
        const total = line.get_price_with_tax();
        const desc = line.get_discount();
        if (conDesc.has(line) && (desc === antes || desc === 0)) {
            base += desc < 100 ? total / (1 - desc / 100) : 0;
        } else {
            resto += total;
        }
    }
    return { base, resto };
}

// Porcentaje que corresponde. `pagos` = [{metodo, importe}] ya cargados; `nuevo` = medio
// que se está por agregar (toma lo que falta). null = no tocar la venta.
// Un solo tipo de pago: su porcentaje. Mezclado: cada parte con su descuento (Sergio,
// 29/12/2026), llevado a un porcentaje parejo sobre los renglones.
function queCorresponde(order, pagos, nuevo) {
    if (!hayDescPago(order)) {
        return null;
    }
    if (order.lines.some((line) => line.refunded_orderline_id)) {
        return null; // devoluciones: como se vendieron
    }
    if (order.pricelist_id?.cristal_sin_desc_pago) {
        return 0; // L1 y L2: pagan siempre lo mismo
    }
    const metodos = pagos.map((p) => p.metodo);
    if (nuevo) {
        metodos.push(nuevo);
    }
    if (!metodos.length) {
        return order.uiState?.cristalElegido || 0;
    }
    const distintos = new Set(metodos.map(pctDe));
    if (distintos.size === 1) {
        return [...distintos][0];
    }
    const { base, resto } = totales(order);
    if (base <= 0) {
        return 0;
    }
    // Cada pago cubre, a precio de lista, su importe sin su descuento. Se cuentan primero
    // los de menos descuento y ninguno cubre más de lo que queda: lo que sobra de un pago
    // (efectivo de más) es vuelto y no lleva descuento.
    let pagado = 0;
    let deLista = 0;
    let restante = base + resto;
    const ordenados = [...pagos].sort((a, b) => pctDe(a.metodo) - pctDe(b.metodo));
    for (const p of ordenados) {
        const factor = 1 - pctDe(p.metodo) / 100;
        const cubre = Math.min(Math.max(p.importe || 0, 0) / factor, restante);
        deLista += cubre;
        pagado += cubre * factor;
        restante -= cubre;
    }
    let descuento;
    if (nuevo) {
        descuento = base + resto - (pagado + restante * (1 - pctDe(nuevo) / 100));
    } else {
        descuento = deLista - pagado;
    }
    const tope = Math.max(...porcentajes(order));
    const pct = Math.round((descuento / base) * 10000) / 100;
    return Math.min(Math.max(pct, 0), tope);
}

// Pone el porcentaje en los renglones. Devuelve true si cambió algo.
function aplicar(order, pct) {
    if (pct === null) {
        return false;
    }
    const antes = aplicado(order);
    let cambio = false;
    for (const line of lineasConDescPago(order)) {
        const actual = line.get_discount();
        if ((actual === antes || actual === 0) && actual !== pct) {
            line.set_discount(pct);
            cambio = true;
        }
    }
    if (order.uiState) {
        order.uiState.cristalAplicado = pct;
    }
    return cambio;
}

function pagosDe(order) {
    return order.payment_ids
        .filter((p) => p.get_amount() !== 0)
        .map((p) => ({ metodo: p.payment_method_id, importe: p.get_amount() }));
}

// `tolerancia`: en un pago mezclado el vuelto y los redondeos mueven el porcentaje unas
// décimas; por debajo de la tolerancia no se toca.
function ajustar(order, pagos, nuevo = null, tolerancia = 0) {
    const pct = queCorresponde(order, pagos, nuevo);
    if (pct === null) {
        return false;
    }
    if (tolerancia && Math.abs(pct - aplicado(order)) <= tolerancia) {
        return false;
    }
    return aplicar(order, pct);
}

function nombresDe(order, pct) {
    return (order.config.payment_method_ids || [])
        .filter((m) => (m.cristal_desc_pago || 0) === pct)
        .map((m) => m.name)
        .join(", ");
}

patch(PosStore.prototype, {
    // Un producto agregado después de elegir el precio entra con el mismo descuento.
    async addLineToCurrentOrder() {
        const res = await super.addLineToCurrentOrder(...arguments);
        try {
            const order = this.get_order();
            if (order && hayDescPago(order)) {
                ajustar(order, pagosDe(order));
            }
        } catch {
            // nunca frenar la venta por esto
        }
        return res;
    },
});

patch(ControlButtons.prototype, {
    get cristalHayDescPago() {
        const order = this.currentOrder;
        return hayDescPago(order) && !order.pricelist_id?.cristal_sin_desc_pago;
    },
    get cristalPct() {
        return this.currentOrder ? aplicado(this.currentOrder) : 0;
    },
    get cristalEtiqueta() {
        const pct = this.cristalPct;
        if (!pct) {
            return _t("Precio de lista");
        }
        return _t("%(medios)s: %(pct)s % menos", {
            medios: nombresDe(this.currentOrder, pct) || _t("Pago mezclado"),
            pct,
        });
    },
    cristalClickDescPago() {
        const order = this.currentOrder;
        const opciones = porcentajes(order);
        const actual = opciones.indexOf(order.uiState?.cristalElegido || 0);
        order.uiState.cristalElegido = opciones[(actual + 1) % opciones.length];
        ajustar(order, pagosDe(order));
    },
});

patch(PaymentScreen.prototype, {
    cristalAvisar(order) {
        const pct = aplicado(order);
        this.notification.add(
            pct
                ? _t("Descuento por tipo de pago: %s %.", pct)
                : _t("Sin descuento por tipo de pago: queda el precio de lista."),
            { type: pct ? "success" : "warning" }
        );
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
        // Se decide ANTES de agregar el pago: el importe sale ya con el descuento.
        if (ajustar(order, pagosDe(order), paymentMethod)) {
            this.cristalAvisar(order);
        }
        return await super.addNewPaymentLine(...arguments);
    },

    deletePaymentLine(uuid) {
        const res = super.deletePaymentLine(...arguments);
        const order = this.currentOrder;
        if (ajustar(order, pagosDe(order))) {
            this.cristalUnPagoAlTotal(order);
            this.cristalAvisar(order);
        }
        return res;
    },

    async validateOrder(isForceValidate) {
        const order = this.currentOrder;
        // Última barrera: no se confirma una venta con más descuento del que corresponde a
        // cómo se cobró. Si hubo que cambiarlo, se frena para revisar el importe.
        const pagos = pagosDe(order);
        const mezclado = new Set(pagos.map((p) => pctDe(p.metodo))).size > 1;
        if (pagos.length && ajustar(order, pagos, null, mezclado ? 0.5 : 0)) {
            this.cristalUnPagoAlTotal(order);
            this.cristalAvisar(order);
            return;
        }
        return await super.validateOrder(...arguments);
    },
});
