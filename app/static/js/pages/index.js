/**
 * Landing Page Logic — SECURITHON LAB 007
 */
import { $, $$ } from '../utils/dom.js';
import { animateCounter, initGlowEffect } from '../utils/animations.js';

document.addEventListener('DOMContentLoaded', () => {
    // ── Topbar scroll effect
    const topbar = document.querySelector('.landing-topbar');
    const onScroll = () => topbar?.classList.toggle('scrolled', window.scrollY > 40);
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();

    // ── Scroll reveal (2026: blur-in + scale + stagger)
    const revealEls = document.querySelectorAll(
        '.intel-card, .cycle-step, .vs-card, .scenario-card, .comp-box, .cap-text, .cap-visual, .section-title, .mission-terminal, .mission-info, .stack-item, .team-card, .lc-phase, .proof-card'
    );
    revealEls.forEach((el, i) => {
        el.style.opacity = '0';
        el.style.transform = 'translateY(32px) scale(0.97)';
        el.style.filter = 'blur(6px)';
        const delay = (i % 6) * 0.07;
        el.style.transition = `opacity 0.8s cubic-bezier(0.16,1,0.3,1) ${delay}s, transform 0.8s cubic-bezier(0.16,1,0.3,1) ${delay}s, filter 0.8s cubic-bezier(0.16,1,0.3,1) ${delay}s`;
    });
    const revealObserver = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                entry.target.style.opacity = '1';
                entry.target.style.transform = 'none';
                entry.target.style.filter = 'blur(0)';
                revealObserver.unobserve(entry.target);
                // Clear inline styles after transition for CSS hovers
                setTimeout(() => {
                    entry.target.style.opacity = '';
                    entry.target.style.transform = '';
                    entry.target.style.filter = '';
                    entry.target.style.transition = '';
                }, 1200);
            }
        });
    }, { threshold: 0.06, rootMargin: '0px 0px -50px 0px' });
    revealEls.forEach(el => revealObserver.observe(el));

    // 1. Stats Animation
    const stats = $$('.stat-number');
    if (stats.length > 0) {
        setTimeout(() => animateCounter(stats), 1000);
    }

    // 2. Card Glow
    const glowCards = $$('.intel-card, .scenario-card');
    if (glowCards.length > 0) {
        initGlowEffect(glowCards);
    }


    // 3. Smooth Scroll
    $$('a[href^="#"]').forEach(anchor => {
        anchor.addEventListener('click', (e) => {
            const href = anchor.getAttribute('href');
            if (href === '#') return;
            e.preventDefault();
            try {
                const target = $(href);
                if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
            } catch (err) {
                console.warn(`Smooth scroll target invalid: ${href}`, err);
            }
        });
    });
});
