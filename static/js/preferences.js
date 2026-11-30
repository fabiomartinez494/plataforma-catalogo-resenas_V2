(() => {
    const storageKey = "catalogo-ui-settings-v1";
    const defaults = {
        theme: "light",
        fontSize: "normal",
        highContrast: false,
        reduceMotion: false,
        categories: ["Videojuegos", "Películas", "Locales"]
    };
    const validFontSizes = ["normal", "large", "larger"];
    const validCategories = defaults.categories;

    function parsePreferences(value) {
        if (!value) {
            return { ...defaults };
        }

        try {
            const parsedValue = JSON.parse(value);
            const parsed = parsedValue && typeof parsedValue === "object" && !Array.isArray(parsedValue)
                ? parsedValue
                : {};
            const categories = Array.isArray(parsed.categories)
                ? parsed.categories.filter(category => validCategories.includes(category))
                : [...defaults.categories];

            return {
                theme: parsed.theme === "dark" ? "dark" : "light",
                fontSize: validFontSizes.includes(parsed.fontSize) ? parsed.fontSize : "normal",
                highContrast: parsed.highContrast === true,
                reduceMotion: parsed.reduceMotion === true,
                categories: categories.length ? categories : [...defaults.categories]
            };
        } catch (error) {
            if (!(error instanceof SyntaxError)) {
                throw error;
            }
            return { ...defaults };
        }
    }

    function applyPreferences(value) {
        const preferences = parsePreferences(value);
        const root = document.documentElement;
        root.dataset.theme = preferences.theme;
        root.dataset.fontScale = preferences.fontSize;
        root.dataset.highContrast = String(preferences.highContrast);
        root.dataset.reduceMotion = String(preferences.reduceMotion);
        document.querySelectorAll(".category-section").forEach(section => {
            section.hidden = !preferences.categories.includes(section.dataset.category);
        });

        const featuredSection = document.querySelector(".featured-section");
        if (featuredSection) {
            const featuredCards = featuredSection.querySelectorAll(".card");
            featuredCards.forEach(card => {
                card.hidden = !preferences.categories.includes(card.dataset.category);
            });
            featuredSection.hidden = ![...featuredCards].some(card => !card.hidden);
        }
    }

    applyPreferences(localStorage.getItem(storageKey));
    window.addEventListener("storage", event => {
        if (event.key === storageKey || event.key === null) {
            applyPreferences(event.key === null ? null : event.newValue);
        }
    });
})();
