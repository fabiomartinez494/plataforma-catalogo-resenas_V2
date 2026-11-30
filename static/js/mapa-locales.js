(() => {
    const mapElement = document.getElementById("locales-map");
    const status = document.getElementById("map-status");
    const filterForm = document.getElementById("map-area-filter");
    if (!mapElement || !status || !filterForm) {
        return;
    }
    if (!window.L) {
        status.textContent = "No se pudo cargar la biblioteca del mapa.";
        return;
    }

    const map = L.map(mapElement).setView([-39.815, -73.245], 12);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution:
            '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
    }).addTo(map);
    const markers = L.layerGroup().addTo(map);
    let activeRequest = 0;
    let timer;

    const initialBounds = [
        mapElement.dataset.west,
        mapElement.dataset.south,
        mapElement.dataset.east,
        mapElement.dataset.north
    ];
    if (initialBounds.every(value => value !== "")) {
        map.fitBounds([
            [Number(initialBounds[1]), Number(initialBounds[0])],
            [Number(initialBounds[3]), Number(initialBounds[2])]
        ]);
    }

    async function loadVisiblePlaces() {
        const requestId = ++activeRequest;
        const bounds = map.getBounds();
        const url = new URL(mapElement.dataset.apiUrl, window.location.origin);
        url.searchParams.set("west", bounds.getWest().toFixed(6));
        url.searchParams.set("south", bounds.getSouth().toFixed(6));
        url.searchParams.set("east", bounds.getEast().toFixed(6));
        url.searchParams.set("north", bounds.getNorth().toFixed(6));
        status.textContent = "Cargando locales de esta zona…";

        try {
            const response = await fetch(url);
            const payload = await response.json();
            if (!response.ok) {
                throw new Error(payload.error || "No se pudieron cargar los locales.");
            }
            if (requestId !== activeRequest) {
                return;
            }
            markers.clearLayers();
            for (const place of payload.items) {
                const popup = document.createElement("div");
                const link = document.createElement("a");
                link.href = place.url;
                link.textContent = place.title;
                popup.appendChild(link);
                if (place.location) {
                    const address = document.createElement("p");
                    address.textContent = place.location;
                    popup.appendChild(address);
                }
                L.marker([place.latitude, place.longitude])
                    .bindPopup(popup)
                    .addTo(markers);
            }
            status.textContent = payload.truncated
                ? `Se muestran 250 locales; acerca el mapa para ver más detalle.`
                : `${payload.items.length} locales en el área visible.`;
        } catch (error) {
            if (requestId === activeRequest) {
                status.textContent = error.message;
            }
        }
    }

    map.on("moveend", () => {
        window.clearTimeout(timer);
        timer = window.setTimeout(loadVisiblePlaces, 250);
    });
    map.whenReady(loadVisiblePlaces);

    filterForm.addEventListener("submit", () => {
        const bounds = map.getBounds();
        filterForm.elements.west.value = bounds.getWest().toFixed(6);
        filterForm.elements.south.value = bounds.getSouth().toFixed(6);
        filterForm.elements.east.value = bounds.getEast().toFixed(6);
        filterForm.elements.north.value = bounds.getNorth().toFixed(6);
    });
})();
