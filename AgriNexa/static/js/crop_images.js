(function () {
    const base = '/static/img/crops/';
    const images = Object.freeze({
        mustard: `${base}mustard.jpg`,
        groundnut: `${base}groundnut.jpg`,
        'ground nut': `${base}groundnut.jpg`,
        peanut: `${base}groundnut.jpg`,
        sunflower: `${base}sunflower.jpg`,
        soybean: `${base}soybean.jpg`,
        soyabean: `${base}soybean.jpg`,
        sesame: `${base}sesame.jpg`,
        sesamum: `${base}sesame.jpg`,
        safflower: `${base}safflower.jpg`,
        'safflower (kusum)': `${base}safflower.jpg`,
        kusum: `${base}safflower.jpg`,
        linseed: `${base}linseed.jpg?v=20260907-2`,
        flaxseed: `${base}linseed.jpg?v=20260907-2`,
        'linseed flaxseed': `${base}linseed.jpg?v=20260907-2`,
        wheat: `${base}wheat.jpg`,
        chana: `${base}chana.jpg`,
        chickpea: `${base}chana.jpg`,
        tomato: `${base}tomato.png?v=20260911-1`
    });

    function normalizeCropName(value) {
        return String(value || '')
            .toLowerCase()
            .replace(/\([^)]*\)/g, match => match.includes('kusum') ? ' kusum ' : ' ')
            .replace(/[^a-z]+/g, ' ')
            .trim();
    }

    window.CROP_IMAGE_MAP = images;
    window.cropImageFor = function cropImageFor(cropName) {
        const key = normalizeCropName(cropName);
        if (images[key]) return images[key];
        if (key.includes('safflower') || key === 'kusum') return images.safflower;
        if (key.includes('linseed') || key.includes('flaxseed')) return images.linseed;
        if (key.includes('chana') || key.includes('chickpea')) return images.chana;
        if (key.includes('soyabean')) return images.soybean;
        if (key.includes('ground nut') || key.includes('peanut')) return images.groundnut;
        return `${base}default.jpg`;
    };

    window.cropPhotoFor = function cropPhotoFor(item) {
        const uploaded = item && (item.photo1_path || (item.photos && item.photos[0]));
        return uploaded || window.cropImageFor(item && (item.crop_name || item.crop_type));
    };
})();
