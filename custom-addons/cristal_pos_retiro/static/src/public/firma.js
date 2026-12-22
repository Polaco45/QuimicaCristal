/* Firma del retiro en la página pública /retiro/<token> (sin dependencias). */
(function () {
    "use strict";
    var cfg = document.getElementById("cfg");
    if (!cfg) {
        return;
    }
    var token = cfg.getAttribute("data-token");
    var channel = cfg.getAttribute("data-channel");
    var pad = document.getElementById("pad");
    var canvas = document.getElementById("canvas");
    var ctx = canvas.getContext("2d");
    var okBtn = document.getElementById("ok");
    var err = document.getElementById("err");
    var hint = document.getElementById("hint");
    var drawing = false;
    var last = null;
    var ink = 0;
    var MIN_INK = 60;

    function resize() {
        var r = pad.getBoundingClientRect();
        var dpr = window.devicePixelRatio || 1;
        canvas.width = Math.round(r.width * dpr);
        canvas.height = Math.round(r.height * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.lineWidth = 2.6;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.strokeStyle = "#10243e";
        ink = 0;
        okBtn.disabled = true;
        hint.style.display = "";
    }

    function pos(e) {
        var r = canvas.getBoundingClientRect();
        return { x: e.clientX - r.left, y: e.clientY - r.top };
    }

    canvas.addEventListener("pointerdown", function (e) {
        e.preventDefault();
        drawing = true;
        last = pos(e);
        if (canvas.setPointerCapture) {
            canvas.setPointerCapture(e.pointerId);
        }
        hint.style.display = "none";
    });
    canvas.addEventListener("pointermove", function (e) {
        if (!drawing) {
            return;
        }
        e.preventDefault();
        var p = pos(e);
        ctx.beginPath();
        ctx.moveTo(last.x, last.y);
        ctx.lineTo(p.x, p.y);
        ctx.stroke();
        ink += Math.abs(p.x - last.x) + Math.abs(p.y - last.y);
        last = p;
        if (ink > MIN_INK) {
            okBtn.disabled = false;
        }
    });
    ["pointerup", "pointercancel", "pointerleave"].forEach(function (ev) {
        canvas.addEventListener(ev, function () {
            drawing = false;
        });
    });

    document.getElementById("clear").addEventListener("click", function () {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        resize();
        err.textContent = "";
    });

    function fail(msg) {
        err.textContent = msg;
        okBtn.disabled = false;
        okBtn.textContent = "Confirmar retiro";
    }

    okBtn.addEventListener("click", function () {
        if (ink <= MIN_INK) {
            err.textContent = "Falta la firma.";
            return;
        }
        okBtn.disabled = true;
        okBtn.textContent = "Guardando…";
        err.textContent = "";
        // La firma se guarda sobre fondo blanco.
        var out = document.createElement("canvas");
        out.width = canvas.width;
        out.height = canvas.height;
        var o = out.getContext("2d");
        o.fillStyle = "#ffffff";
        o.fillRect(0, 0, out.width, out.height);
        o.drawImage(canvas, 0, 0);
        fetch("/retiro/" + token + "/firmar", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                jsonrpc: "2.0",
                method: "call",
                params: { signature: out.toDataURL("image/png"), channel: channel },
            }),
        })
            .then(function (r) {
                return r.json();
            })
            .then(function (data) {
                var res = data ? data.result : null;
                if (res && res.ok) {
                    document.getElementById("form").style.display = "none";
                    document.getElementById("done").style.display = "";
                    window.scrollTo(0, 0);
                } else {
                    fail((res && res.error) || "No se pudo guardar. Probá de nuevo.");
                }
            })
            .catch(function () {
                fail("Sin conexión. Probá de nuevo.");
            });
    });

    window.addEventListener("resize", function () {
        if (!ink) {
            resize();
        }
    });
    resize();
})();
