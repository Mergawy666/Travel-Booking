// main.js - wires events together:  event -> update state -> derive data -> render.
import { state, visibleTrips, previewTotal } from './state.js';
import * as api from './api.js';
import * as view from './render.js';

const $ = (selector) => document.querySelector(selector);
let lastBookingsJson = '';   // lets polling skip re-rendering when nothing changed (keeps keyboard focus)

function renderAll() {
  view.renderTrips($('#trip-list'), $('#trip-count'), visibleTrips());
  const total = previewTotal($('#trip').value, $('#travelers').value);
  $('#price-preview').textContent = total ? `Estimated total: $${total.toLocaleString('en-US')}` : '';
  view.renderFieldErrors(state.errors);
  view.renderMessage($('#form-message'), state.message.text, state.message.ok);
}

async function loadTrips() {
  state.trips = (await api.getTrips()).trips;
  view.renderTripOptions($('#trip'), state.trips);
  renderAll();
}

async function loadBookings(force = false) {
  if (!state.lookupEmail) return;
  const { bookings } = await api.getBookings(state.lookupEmail);
  const json = JSON.stringify(bookings);
  if (force || json !== lastBookingsJson) {       // only touch the DOM when data changed
    lastBookingsJson = json;
    state.bookings = bookings;
    view.renderBookings($('#booking-list'), state.bookings);
    view.renderMessage($('#lookup-message'), bookings.length ? '' : 'No bookings found for this email.', true);
  }
}

// ----- J1: filters (the form's "input" event fires on every change) -----
$('#filter-form').addEventListener('input', (event) => {
  const { name, value } = event.target;
  state.filters[name] = value;
  renderAll();
});
$('#clear-filters').addEventListener('click', () => {
  $('#filter-form').reset();
  state.filters = { search: '', category: 'all', maxPrice: '' };
  renderAll();
});

// Event delegation: ONE listener for all "Book" buttons, even ones created later.
$('#trip-list').addEventListener('click', (event) => {
  const button = event.target.closest('.book-btn');
  if (!button) return;
  $('#trip').value = button.dataset.tripId;
  $('#booking-form').scrollIntoView({ behavior: 'smooth' });
  $('#name').focus();
  renderAll();
});
$('#booking-form').addEventListener('input', renderAll);

// ----- J2: submit a booking (the browser validated first; the SERVER validates again) -----
$('#booking-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  // IMPORTANT: event.currentTarget becomes null after the first "await", so keep the form in a variable now.
  const formElement = event.currentTarget;
  const values = Object.fromEntries(new FormData(formElement));
  const payload = { trip_id: Number(values.trip_id), name: values.name, email: values.email, travelers: Number(values.travelers) };
  try {
    const { booking } = await api.createBooking(payload);
    state.errors = {};
    state.message = { text: `Booking #${booking.id} received - pending approval.`, ok: true };
    state.lookupEmail = payload.email;
    $('#lookup-email').value = payload.email;
    formElement.reset();
    await Promise.all([loadTrips(), loadBookings(true)]);
  } catch (error) {
    state.errors = error.data?.fields || {};
    if (error.status) state.message = { text: error.message, ok: false };         // server said no (4xx/5xx)
    else if (error instanceof TypeError && /fetch/i.test(error.message)) state.message = { text: 'Cannot reach the server.', ok: false };
    else { state.message = { text: 'Something went wrong in the page. See the browser console.', ok: false }; console.error(error); }
    renderAll();
    if (error.status === 409) loadTrips().catch(() => {});   // seats may have changed
  }
});

// ----- J3: look up, cancel, delete -----
$('#lookup-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  state.lookupEmail = $('#lookup-email').value.trim();
  try { await loadBookings(true); }
  catch (error) { view.renderMessage($('#lookup-message'), error.message, false); }
});

$('#booking-list').addEventListener('click', async (event) => {
  const button = event.target.closest('button[data-action]');
  if (!button) return;
  const { action, id } = button.dataset;
  try {
    if (action === 'cancel') await api.cancelBooking(id, state.lookupEmail);
    else await api.deleteBooking(id, state.lookupEmail);
    await Promise.all([loadTrips(), loadBookings(true)]);   // cancelling frees seats
    view.renderMessage($('#lookup-message'), action === 'cancel' ? 'Booking cancelled.' : 'Record deleted.', true);
  } catch (error) {
    view.renderMessage($('#lookup-message'), error.message, false);
  }
});

// Simulated approval happens on the server; poll every 5 seconds to show the new status.
setInterval(() => loadBookings().catch(() => {}), 5000);

loadTrips().catch(() => view.renderMessage($('#form-message'), 'Cannot reach the server.', false));
