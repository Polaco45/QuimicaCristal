/** @odoo-module **/
// Centro de contenidos. Cada pantalla pide sus datos al abrirse; la pantalla abierta se refresca sola cada minuto.
import { registry } from "@web/core/registry";
import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

const PANTALLAS = [
    ["hoy", "Hoy", "fa-bolt"], ["aprobar", "Aprobar", "fa-check-square-o"], ["calendario", "Calendario", "fa-calendar"],
    ["pauta", "Pauta", "fa-bullhorn"], ["analisis", "Qué funciona", "fa-line-chart"], ["ideas", "Ideas", "fa-lightbulb-o"],
    ["material", "Tu material", "fa-camera"], ["equipo", "Equipo", "fa-users"],
].map(([clave, nombre, icono]) => ({ clave, nombre, icono }));
const PANEL = "cristal.contenido.panel";
const PIEZA = "cristal.contenido.pieza";
const p2 = (n) => String(n).padStart(2, "0");
const iso = (d) => `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
const aFecha = (s) => new Date(s + "T12:00:00");
const mas = (s, n) => { const d = aFecha(s); d.setDate(d.getDate() + n); return iso(d); };
const lunes = (s) => mas(s, -((aFecha(s).getDay() + 6) % 7));

export class CristalContenidos extends Component {
    static template = "cristal_contenidos.Centro";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.aviso = useService("notification");
        this.pantallas = PANTALLAS;
        this.s = useState({
            pantalla: "hoy", base: null, datos: {}, error: "", hora: "", ocupado: false,
            desde: null, publico: "", dias: 7, ficha: null, slide: {}, cambio: null, textoCambio: "",
            editar: null, idea: "", ideaPublico: "cf", nota: "", subiendo: "",
        });
        onWillStart(async () => { await this.cargar(); });
        this.reloj = setInterval(() => { if (!document.hidden && !this.s.ocupado) this.cargar(); }, 60000);
        onWillUnmount(() => clearInterval(this.reloj));
    }

    msg(e) { return e?.data?.message || e?.message || "No se pudo completar."; }

    async cargar() {
        try {
            const base = await this.orm.call(PANEL, "get_base", []);
            this.s.base = base;
            this.s.desde = this.s.desde || lunes(base.hoy);
            const p = this.s.pantalla;
            const args = p === "calendario" ? [this.s.desde, mas(this.s.desde, 27)] : p === "pauta" ? [this.s.dias] : [];
            const datos = await this.orm.call(PANEL, "get_" + p, args);
            if (p === this.s.pantalla) this.s.datos[p] = datos;
            this.s.error = "";
            const h = new Date();
            this.s.hora = `${p2(h.getHours())}:${p2(h.getMinutes())}`;
        } catch (e) { this.s.error = this.msg(e); }
    }

    async ir(p) { this.s.pantalla = p; this.s.ficha = null; await this.cargar(); }

    async hacer(fn, ok) {
        if (this.s.ocupado) return;
        this.s.ocupado = true;
        try { await fn(); if (ok) this.aviso.add(ok, { type: "success" }); }
        catch (e) { this.aviso.add(this.msg(e), { type: "danger" }); }
        this.s.ocupado = false;
        await this.cargar();
    }

    // ------------------------------------------------------------ textos
    async verDias(n) { this.s.dias = n; await this.cargar(); }
    get d() { return this.s.datos[this.s.pantalla]; }
    nom(lista, k) { return (this.s.base[lista].find((x) => x[0] === k) || [k, k])[1]; }
    plata(n) { return n === null || n === undefined ? "–" : "$" + Math.round(n).toLocaleString("es-AR"); }
    num(n) { return Math.round(n || 0).toLocaleString("es-AR"); }
    fecha(s, largo) { return aFecha(s).toLocaleDateString("es-AR", largo ? { weekday: "long", day: "numeric", month: "long" } : { weekday: "short", day: "numeric", month: "numeric" }).replace(/-/g, "/"); }
    dia(s) { return aFecha(s).getDate(); }
    cambioPct(a, b) { return b ? Math.round((a / b - 1) * 100) : null; }
    signo(n) { return (n > 0 ? "+" : "") + n + " %"; }
    ancho(v, lista, k) { const m = Math.max(...lista.map((x) => x[k] || 0), 1); return `width:${Math.max(2, (100 * (v || 0)) / m)}%`; }
    alto(v, k) { const m = Math.max(...this.d.serie.map((x) => x[k]), 1); return `height:${Math.max(v ? 3 : 0, (100 * v) / m)}%`; }

    // ------------------------------------------------------------ calendario
    get semanas() {
        const piezas = (this.d || []).filter((p) => !this.s.publico || p.publico === this.s.publico);
        const res = [];
        for (let w = 0; w < 4; w++) {
            const dias = [];
            for (let i = 0; i < 7; i++) {
                const f = mas(this.s.desde, w * 7 + i);
                dias.push({ f, hoy: f === this.s.base.hoy, pasado: f < this.s.base.hoy, piezas: piezas.filter((p) => p.dia === f) });
            }
            res.push({ clave: dias[0].f, dias });
        }
        return res;
    }
    async mover(n) { this.s.desde = n ? mas(this.s.desde, n) : lunes(this.s.base.hoy); await this.cargar(); }

    // ------------------------------------------------------------ piezas
    async abrir(id) {
        try { this.s.ficha = await this.orm.call(PANEL, "get_pieza", [id]); } catch (e) { this.aviso.add(this.msg(e), { type: "danger" }); }
    }
    cerrar() { this.s.ficha = null; this.s.cambio = null; this.s.editar = null; }
    get grupos() {
        const g = {};
        for (const p of this.d || []) (g[p.dia] = g[p.dia] || []).push(p);
        return Object.keys(g).sort().map((dia) => ({ dia, piezas: g[dia], listas: g[dia].filter((p) => p.estado === "aprobar" && p.canal === "organico") }));
    }
    foto(p) { return p.media[this.s.slide[p.id] || 0]; }
    pasar(p, n) { this.s.slide[p.id] = ((this.s.slide[p.id] || 0) + n + p.media.length) % p.media.length; }
    async aprobar(piezas) {
        await this.hacer(() => this.orm.call(PIEZA, "accion_aprobar", [piezas.map((p) => p.id)]),
            piezas.length > 1 ? `${piezas.length} piezas aprobadas` : "Aprobada");
        this.cerrar();
    }
    get sola() { return Boolean(this.s.base && this.s.base.conexion.salida_sola); }
    async gusto(p) { await this.hacer(() => this.orm.call(PIEZA, "accion_opinar", [[p.id], "bien"]), "Anotado: más así"); this.cerrar(); }
    pedir(p) { this.s.cambio = p.id; this.s.textoCambio = ""; this.s.editar = null; }
    async enviarCambio(p) {
        const salio = p.estado === "publicada";
        await this.hacer(() => this.orm.call(PIEZA, salio ? "accion_opinar" : "accion_pedir_cambio",
            salio ? [[p.id], "mal", this.s.textoCambio] : [[p.id], this.s.textoCambio]), "Anotado: no se repite");
        this.cerrar();
    }
    async descartar(p) { await this.hacer(() => this.orm.call(PIEZA, "accion_descartar", [[p.id]]), "Descartada"); this.cerrar(); }
    editar(p) { this.s.editar = { id: p.id, texto: p.texto, dia: p.dia, hora: p.hora }; this.s.cambio = null; }
    async guardar() {
        const { id, ...vals } = this.s.editar;
        await this.hacer(() => this.orm.call(PIEZA, "accion_editar", [[id], vals]), "Guardado");
        this.cerrar();
    }

    // ------------------------------------------------------------ ideas y material
    async agregarIdea() {
        const t = this.s.idea.trim();
        if (!t) return;
        await this.hacer(() => this.orm.call("cristal.contenido.idea", "agregar", [t, this.s.ideaPublico]), "Idea guardada: entra primera en la próxima tanda");
        this.s.idea = "";
    }
    async descartarIdea(i) { await this.hacer(() => this.orm.write("cristal.contenido.idea", [i.id], { estado: "descartada" })); }
    async subir(ev) {
        const archivos = [...ev.target.files];
        ev.target.value = "";
        for (const [i, a] of archivos.entries()) {
            this.s.subiendo = `Subiendo ${i + 1} de ${archivos.length}…`;
            const f = new FormData();
            f.append("csrf_token", odoo.csrf_token);
            f.append("nota", this.s.nota);
            f.append("archivo", a);
            try {
                const r = await fetch("/contenidos/material/subir", { method: "POST", body: f });
                const j = await r.json().catch(() => ({ error: "El archivo es demasiado grande o se cortó la conexión." }));
                if (j.error) this.aviso.add(`${a.name}: ${j.error}`, { type: "danger" });
            } catch { this.aviso.add(`${a.name}: se cortó la conexión.`, { type: "danger" }); }
        }
        this.s.subiendo = ""; this.s.nota = "";
        await this.cargar();
    }
    async traerAhora() { await this.hacer(() => this.orm.call("cristal.contenido.conexion", "accion_traer", [[this.s.base.conexion.id]]), "Datos actualizados"); }
    conexion() { this.action.doAction("cristal_contenidos.action_conexion"); }
}
registry.category("actions").add("cristal_contenidos", CristalContenidos);
