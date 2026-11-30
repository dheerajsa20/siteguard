// Placeholder until this screen is built.
import { emptyState } from "../ui.js";
export function mount(root) {
  root.innerHTML = `<div class="card">${emptyState({ iconName: "info", title: "This screen is being built", text: "It arrives in the next build phase." })}</div>`;
  return {};
}
