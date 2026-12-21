export function readEditorSettings() {
    try {
        return JSON.parse(localStorage.getItem('seclab_settings')) || {};
    } catch {
        return {};
    }
}
