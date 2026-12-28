/**
 * Tactical Animation Module
 */

export function animateCounter(elements) {
    elements.forEach(stat => {
        const target = +stat.getAttribute('data-val');
        const count = +stat.innerText.replace(/[^0-9]/g, '');
        const increment = target / 100;

        if (count < target) {
            const newVal = Math.ceil(count + increment);
            stat.innerText = newVal.toLocaleString() + (stat.innerText.includes('%') ? '%' : '+');
            setTimeout(() => animateCounter([stat]), 20);
        } else {
            stat.innerText = target.toLocaleString() + (stat.innerText.includes('%') ? '%' : '+');
        }
    });
}

export function initGlowEffect(cards) {
    cards.forEach(card => {
        card.addEventListener('mousemove', e => {
            const rect = card.getBoundingClientRect();
            const x = e.clientX - rect.left;
            const y = e.clientY - rect.top;
            card.style.background = `radial-gradient(circle at ${x}px ${y}px, rgba(255,255,255,0.03) 0%, rgba(13,17,23,0.4) 50%)`;
        });
        card.addEventListener('mouseleave', () => {
            card.style.background = '';
        });
    });
}
