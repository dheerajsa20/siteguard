// Unknown address.
import { emptyState } from "../ui.js";
import { icon } from "../icons.js";
export function mount(root) {
  root.innerHTML = `<div class="card">${emptyState({ iconName: "info", title: "Page not found",
    text: "This address does not exist in the SiteGuard console.",
    action: `<a class="btn" href="/" data-link>${icon("overview")}Go to the overview</a>` })}</div>`;
  return {};
}
