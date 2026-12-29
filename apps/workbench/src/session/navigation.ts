// WebView2 can start a request before the host cancels NavigationStarting.
// Cancel document-initiated departures earlier too. The native allowlist stays
// in force for browsers without this API and for non-cancelable transitions.
export function guardDocumentNavigation(): void {
  const navigation = (window as Window & { navigation?: EventTarget }).navigation;
  navigation?.addEventListener("navigate", (event) => {
    if (!event.cancelable) return;
    const { destination, downloadRequest } = event as Event & {
      destination: { url: string };
      downloadRequest?: string | null;
    };
    const target = new URL(destination.url);
    // A local Blob download is an export, not a document replacement.
    if (downloadRequest != null && target.protocol === "blob:" && target.origin === location.origin) return;
    if (target.protocol !== location.protocol || target.host !== location.host ||
        target.username || target.password) {
      event.preventDefault();
    }
  });
}
