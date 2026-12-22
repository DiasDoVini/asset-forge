# UI polish plan (Oct 2026)

Based on an analysis of the running app at 1440×900, 760 and 420 px wide and of `web/src`.
The information architecture is solid and the dark theme is consistent. The gaps are polish: loading and error
states, native browser dialogs, a crowded gallery toolbar, accessibility of icon-only buttons, and
inconsistencies between screens.

## Main findings

1. **Loading and error states.** Today they are raw text with no way to recover. "Loading…" and the red error
   appear without a link back. In the gallery, the grid stays blank before the empty state shows up.
2. **`window.confirm` and `window.prompt` in 17 places.** They break the theme and keyboard focus.
3. **Gallery toolbar.** It takes 3 rows at 1440 px and 5 rows at 760 px.
4. **Icon-only buttons without an accessible name.** `Tooltip` exists but is not used. Controls that only appear on
   hover cannot be reached with the keyboard.
5. **"Generate" on a narrow screen.** The list of ~30 pipelines buries the form.
6. **Pipeline titles mix English and Portuguese.**
7. **Tabs and segments.** There are five different implementations.
8. **Native `<select>`.** Styled in different ways (heights `h-7`, `h-8` and `h-9`).
9. **Page headers.** Sizes, margins and max widths do not match across screens.
10. **Generate form validation.** It is weak (a small "missing: prompt"), and descriptions appear truncated.
11. **Job progress.** It is only visible on the jobs page.
12. **Default route.** There is none; an unknown URL shows a blank screen.
13. **Asset side panel.** It does not separate what is read-only from what is editable, and inputs have no label.
14. **Hover-only controls.** The card checkbox, folder actions and the pin.
15. **Minor details.**
    - Text of 10 to 11 px.
    - The Home subtitle shows a disk path.
    - Home has no empty state.
    - Toasts cover the editor timeline.
    - There is an emoji in the empty state.

## Work items

- **W1** `PageState`: loading, error (with Back and Retry) and empty, on every page.
- **W2** `ConfirmDialog` and `PromptDialog` (`useConfirm`) in place of `window.confirm/prompt`.
- **W3** Regrouped gallery toolbar: search, modality, a collapsible Filters button, "New" in a menu and "Import".
- **W4** `aria-label` and `Tooltip` on icon-only buttons; hover controls visible on focus.
- **W5** A single `NativeSelect` primitive.
- **W6** Generate: responsive pipeline selector, clear validation and untruncated descriptions.
- **W7** Persistent indicator of active jobs (progress in the sidebar), with a "Done" toast and an Open button.
- **W8** Tabs and segments unified on the Base UI Tabs.
- **W9** `PageHeader` and a common layout grid.
- **W10** Asset panel in sections: Organization, Details (with labels and Save only when there are changes) and Generation.
- **W11** Default route (404) and a Project › folder › asset breadcrumb.
- **W12** Pipeline titles in Portuguese on the client.
- **W13** Minimum text size of 12 px and toasts at the top.

## Leave alone

- Sidebar architecture.
- Project tabs in the URL and the folder's `?f=`.
- Folder tree with drag and drop.
- AssetPicker.
- Job cards (retry, variation, edit and retry).
- The Setup and Options > ComfyUI screens.
- Cache invalidation over WebSocket.
- Theme tokens.
