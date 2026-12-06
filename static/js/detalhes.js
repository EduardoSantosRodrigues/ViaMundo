document.addEventListener("DOMContentLoaded", () => {
    const elementoMapa = document.getElementById("mapa-destino");
    if (!elementoMapa || typeof L === "undefined") {
        return;
    }

    const latitude = Number(elementoMapa.dataset.latitude);
    const longitude = Number(elementoMapa.dataset.longitude);
    if (
        !Number.isFinite(latitude) ||
        !Number.isFinite(longitude) ||
        latitude < -90 ||
        latitude > 90 ||
        longitude < -180 ||
        longitude > 180
    ) {
        elementoMapa.textContent = "Localização indisponível.";
        return;
    }

    const mapa = L.map(elementoMapa).setView([latitude, longitude], 14);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "&copy; OpenStreetMap contributors"
    }).addTo(mapa);
    L.marker([latitude, longitude]).addTo(mapa);
});
