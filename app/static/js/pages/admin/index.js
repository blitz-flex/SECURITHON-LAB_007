/* Admin — Main Orchestrator */
import { handleActions } from '../../utils/actions.js';
import { loadFleet, initFleetSearch, openOperativeModal, deleteOperative, sortFleet, toggleSelectOperative, toggleSelectAllOperatives, executeBulkAction, toggleExportMenu, exportFleetData } from './users.js?v=8';
import { loadCurriculum, initLabEditor, openLabEditor, deleteLab, toggleLabState } from './labs.js?v=8';
import { loadAnalytics, loadIntelligence, loadInfrastructure, restartNode, toggleLockdown, toggleMonitor, syncAllInfraNodes, restartLoadBalancer, loadAiMentorAnalytics, openAiConversation } from './analytics.js?v=10';
import { loadSessions, kickSession, kickAllSessions, openSessionGeoModal } from './sessions.js?v=7';
import { loadAuditLogs, initSettingsManager, syncMaintenanceUI, initActionButtons, initTelemetry, initLogFeed, initShell } from './system.js?v=5';

handleActions({
    openOperativeModal: ({ user }) => openOperativeModal(Number(user)),
    deleteOperative: ({ user }) => deleteOperative(Number(user)),
    sortFleet: ({ column }) => sortFleet(column),
    toggleExportMenu,
    exportFleetData: ({ format }) => exportFleetData(format),
    openSessionGeoModal: ({ user }) => openSessionGeoModal(Number(user)),
    kickSession: ({ user }) => kickSession(Number(user)),
    kickAllSessions,
    openLabEditor: ({ lab }) => openLabEditor(lab),
    closeLabEditor: () => { document.getElementById('labModal').style.display = 'none'; },
    deleteLab: ({ lab }) => deleteLab(lab),
    toggleLabState: ({ lab, enable }) => toggleLabState(lab, enable === 'true'),
    restartNode: ({ node }) => restartNode(node),
    toggleLockdown: ({ node }) => toggleLockdown(node),
    toggleMonitor: ({ node }) => toggleMonitor(node),
    syncAllInfraNodes,
    restartLoadBalancer,
    openAiConversation: ({ index }) => openAiConversation(Number(index)),
    closeModal: ({ modal }) => document.getElementById(modal)?.classList.remove('show'),
});

document.addEventListener('DOMContentLoaded', () => {
    _initTabs();
    initTelemetry();
    initLogFeed();
    initFleetSearch();
    initActionButtons();
    initLabEditor();
    initSettingsManager();
    initShell();

    // Close modals
    document.querySelectorAll('.close-modal').forEach(btn => {
        btn.onclick = () => document.querySelectorAll('.modal-overlay').forEach(m => m.classList.remove('show'));
    });

    // Heatmap
    const cells = document.querySelectorAll('.heat-cell');
    if (cells.length) {
        setInterval(() => {
            const c = cells[Math.floor(Math.random() * cells.length)];
            c.className = 'heat-cell ' + ['', 'active-low', 'active-med', 'active-high'][Math.floor(Math.random() * 4)];
        }, 1000);
    }

    syncAll();
    setInterval(syncAll, 15000);
});

async function syncAll() {
    await Promise.all([
        loadAnalytics(),
        loadFleet(),
        loadCurriculum(),
        loadAuditLogs(),
        loadIntelligence(),
        loadAiMentorAnalytics(),
        loadInfrastructure(),
        loadSessions(),
    ]);
    syncMaintenanceUI();
}

function _initTabs() {
    const navItems = document.querySelectorAll('.nav-item');
    const tabContents = document.querySelectorAll('.tab-content');
    const allowedTabs = new Set(Array.from(navItems).map(i => i.getAttribute('data-tab')).filter(Boolean));
    const tabRouteMap = {
        overview: '/admin/overview',
        fleet: '/admin/fleet',
        intelligence: '/admin/intelligence',
        aimentor: '/admin/aimentor',
        infra: '/admin/infra',
        curriculum: '/admin/curriculum',
        logs: '/admin/logs',
        settings: '/admin/settings',
    };
    const routeTabMap = Object.fromEntries(Object.entries(tabRouteMap).map(([tab, route]) => [route, tab]));

    const getTabFromPath = () => {
        const path = window.location.pathname.replace(/\/+$/, '') || '/';
        if (routeTabMap[path]) return routeTabMap[path];
        if (path === '/admin') return 'overview';
        return null;
    };

    const getTabFromUrl = () => {
        const fromPath = getTabFromPath();
        if (fromPath && allowedTabs.has(fromPath)) return fromPath;
        const params = new URLSearchParams(window.location.search);
        const tab = params.get('tab');
        return allowedTabs.has(tab) ? tab : null;
    };

    const setTabInUrl = (tab) => {
        const route = tabRouteMap[tab];
        if (!route) return;
        window.history.pushState({ tab }, '', route);
    };

    const activateTab = (tab) => {
        if (!allowedTabs.has(tab)) return;
        navItems.forEach(i => i.classList.remove('active'));
        tabContents.forEach(t => t.classList.remove('active'));
        const navItem = Array.from(navItems).find(i => i.getAttribute('data-tab') === tab);
        navItem?.classList.add('active');
        document.getElementById(`tab-${tab}`)?.classList.add('active');
    };

    const initialTab = getTabFromUrl() || Array.from(navItems).find(i => i.classList.contains('active'))?.getAttribute('data-tab');
    if (initialTab) activateTab(initialTab);

    navItems.forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            const target = item.getAttribute('data-tab');
            if (!target || !allowedTabs.has(target)) return;
            activateTab(target);
            setTabInUrl(target);
        });
    });

    window.addEventListener('popstate', () => {
        const tab = getTabFromUrl();
        if (tab) activateTab(tab);
    });
}
