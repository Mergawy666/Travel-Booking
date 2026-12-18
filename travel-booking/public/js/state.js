// state.js - the single source of truth, plus "derived data" calculated from it.
export const state = {
  trips: [],                                              // from the server
  bookings: [],                                           // from the server (for lookupEmail)
  lookupEmail: '',
  filters: { search: '', category: 'all', maxPrice: '' }, // from the filter form
  message: { text: '', ok: true },                        // feedback under the booking form
  errors: {},                                             // field errors from the server
};

// Derived data: which trips match the filters? (original array is untouched)
export function visibleTrips() {
  const { search, category, maxPrice } = state.filters;
  const text = search.trim().toLowerCase();
  return state.trips.filter((t) =>
    (!text || `${t.destination} ${t.country}`.toLowerCase().includes(text)) &&
    (category === 'all' || t.category === category) &&
    (maxPrice === '' || t.price <= Number(maxPrice)));
}

// Derived data: price preview for the form
export function previewTotal(tripId, travelers) {
  const trip = state.trips.find((t) => t.id === Number(tripId));
  return trip ? trip.price * Number(travelers || 0) : 0;
}
