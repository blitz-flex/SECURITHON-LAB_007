import { escapeHtml } from './dom.js?v=2';

/** Only GitHub's own advisory pages are linked; the feed is third-party text. */
function advisoryUrl(value) {
    try {
        const url = new URL(value);
        return url.protocol === 'https:' && url.hostname === 'github.com' ? url.href : null;
    } catch {
        return null;
    }
}

/** Markup for one NVD, GitHub Advisory or Artifact Hub record. Everything in `entry` is untrusted. */
export function intelCardMarkup(stage, entry, ui) {
    const badge = (value, level = 'medium') =>
        value ? `<span class="intel-card-severity sev-${escapeHtml(level)}">${escapeHtml(value)}</span>` : '';
    const severity = () => badge(entry.severity, String(entry.severity || '').toLowerCase());

    if (stage === 'commit') {
        return `
            <div class="intel-card-header">
                <span class="intel-card-id">${escapeHtml(entry.id || 'N/A')}</span>
                ${severity()}
                ${badge(entry.cvss_score && `CVSS ${entry.cvss_score}`)}
                <span class="intel-card-date">${escapeHtml(entry.published)}</span>
            </div>
            <div class="intel-card-desc">${escapeHtml(entry.description || ui.no_description_available)}</div>
            <div style="margin-top: 6px; font-size: 0.62rem; color: #00ff87; font-weight: 700;">
                <i class="fas fa-expand-alt" style="margin-right: 4px;"></i> ${ui.intel_view}
            </div>`;
    }
    if (stage === 'build') {
        const url = advisoryUrl(entry.html_url);
        return `
            <div class="intel-card-header">
                <span class="intel-card-id">${escapeHtml(entry.ghsa_id || 'N/A')}</span>
                ${entry.cve_id ? `<span class="intel-card-id" style="opacity: 0.6;">${escapeHtml(entry.cve_id)}</span>` : ''}
                ${severity()}
                <span class="intel-card-date">${escapeHtml(entry.published_at)}</span>
            </div>
            <div class="intel-card-desc">${escapeHtml(entry.summary || ui.no_summary)}</div>
            ${url ? `<a class="intel-card-link" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer"><i class="fas fa-external-link-alt"></i> ${ui.inspect_ghsa}</a>` : ''}`;
    }
    if (stage === 'cluster') {
        return `
            <div class="intel-card-header">
                <span class="intel-card-id">${escapeHtml(entry.name || 'N/A')}</span>
                ${badge(entry.version && `v${entry.version}`)}
                ${entry.repository ? `<span class="intel-card-date">${escapeHtml(entry.repository)}</span>` : ''}
            </div>
            <div class="intel-card-desc">${escapeHtml(entry.description || ui.no_description)}</div>
            <button class="intel-card-link" style="background: none; border: none; padding: 0; font-family: inherit; cursor: pointer; text-align: left;">
                <i class="fas fa-expand-alt" style="margin-right: 4px; color: #a371f7;"></i> ${ui.intel_view}
            </button>`;
    }
    return '';
}
