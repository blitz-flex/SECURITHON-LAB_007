// Localize the view only. The editor and API keep the original lab metadata.
export function localizeLab(lab) {
    const copy = window.labTranslations?.[lab.is_live ? lab.file_context : lab.id] ?? lab.translation_ka;
    if (!copy) return lab;
    const title = lab.is_live
        ? [...new Set([lab.target_vendor, lab.target_product, copy.title].filter(Boolean))].join(' · ')
        : copy.title;
    const briefing = lab.is_live ? lab.situation_report || lab.briefing : copy.briefing;
    return { ...lab, ...copy, title, display_title: title, briefing, situation_report: briefing,
        description: copy.description || copy.task, category: lab.is_live ? `${lab.year} / ${copy.title}` : lab.category };
}
