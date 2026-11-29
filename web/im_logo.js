// Infinite Movie: draws the MM titlebar logo on every node of this pack (copy of the MM Nodepack
// logo helper, no dependency on that pack). Matches nodes by python_module, so nodes of other packs
// with similar names stay untouched.

import { app } from "../../scripts/app.js";

const LOGO_SVG = "data:image/svg+xml;utf8," + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 15 16" width="15" height="16" shape-rendering="crispEdges">' +
    '<g fill="#FF0000">' +
    '<path d="M0 0h15v6h-1V2H8v4H7V2H1v4H0Z"/>' +
    '<path transform="translate(0 16) scale(1 -1)" d="M0 0h15v6h-1V2H8v4H7V2H1v4H0Z"/>' +
    "</g></svg>");

let logoImg = null;

function getLogo() {
    if (!logoImg && typeof Image !== "undefined") {
        logoImg = new Image();
        logoImg.onload = () => app.canvas?.setDirty(true, true);
        logoImg.src = LOGO_SVG;
    }
    return logoImg;
}

function attachLogo(nodeType) {
    if (!nodeType?.prototype || nodeType.prototype._imLogoAttached) return;
    nodeType.prototype._imLogoAttached = true;
    const orig = nodeType.prototype.onDrawForeground;
    nodeType.prototype.onDrawForeground = function (ctx) {
        const r = orig?.apply(this, arguments);
        const img = getLogo();
        if (!img?.complete || !img.naturalWidth || this.flags?.collapsed) return r;
        const titleH = (typeof window !== "undefined" && window.LiteGraph?.NODE_TITLE_HEIGHT) || 30;
        const { naturalWidth, naturalHeight } = img;
        const x = (this.size?.[0] ?? 200) - naturalWidth - 8;
        const y = -Math.round((titleH + naturalHeight) / 2);
        const prevSmooth = ctx.imageSmoothingEnabled;
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(img, x, y);
        ctx.imageSmoothingEnabled = prevSmooth;
        return r;
    };
}

app.registerExtension({
    name: "infinite_movie.logo",

    async beforeRegisterNodeDef(nodeType, nodeData) {
        if (!String(nodeData?.python_module || "").includes("infinite-movie")) return;
        attachLogo(nodeType);
    },
});
