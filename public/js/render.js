// render.js - turns state into DOM. Uses textContent (never innerHTML) so user text can't run as HTML (XSS).
const money = (n) => `$${n.toLocaleString('en-US')}`;

// Small helper: make an element with optional class and text.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function renderTrips(list, countEl, trips) {
  countEl.textContent = `${trips.length} trip${trips.length === 1 ? '' : 's'} found`;
  list.replaceChildren(...trips.map((t) => {
    const card = el('li', 'card');
    const soldOut = t.seats_left === 0;
    const button = el('button', 'book-btn', soldOut ? 'Sold out' : `Book ${t.destination}`);
    button.dataset.tripId = t.id;       // used by event delegation in main.js
    button.disabled = soldOut;
    card.append(
      el('h3', '', `${t.destination}, ${t.country}`),
      el('span', 'tag', t.category),
      el('p', 'meta', `Departs ${t.depart_date} · ${t.nights} nights`),
      el('p', '', t.description),
      el('p', 'price', `${money(t.price)} per person`),
      el('p', t.seats_left <= 3 ? 'meta low' : 'meta', `${t.seats_left} seats left`),
      button);
    return card;
  }));
}

export function renderTripOptions(select, trips) {
  const previous = select.value;       // keep the user's choice when the list refreshes
  select.replaceChildren(el('option', '', 'Select a trip…'), ...trips.map((t) => {
    const option = el('option', '', `${t.destination} (${t.depart_date}) - ${t.seats_left} left`);
    option.value = t.id;
    return option;
  }));
  select.firstChild.value = '';
  select.value = previous;
}

export function renderMessage(element, text, ok) {
  element.textContent = text;
  element.className = ok ? 'ok' : 'fail';
}

export function renderFieldErrors(errors) {
  for (const field of ['trip_id', 'name', 'email', 'travelers']) {
    document.querySelector(`#err-${field}`).textContent = errors[field] || '';
  }
}

export function renderBookings(list, bookings) {
  list.replaceChildren(...bookings.map((b) => {
    const item = el('li', 'booking');
    const actions = el('div', 'actions');
    const make = (label, action, cls) => {
      const btn = el('button', cls, label);
      btn.dataset.action = action;     // "cancel" or "delete" - read by event delegation
      btn.dataset.id = b.id;
      return btn;
    };
    if (b.status !== 'cancelled') actions.append(make('Cancel booking', 'cancel', 'danger'));
    else actions.append(make('Delete record', 'delete', 'secondary'));
    item.append(
      el('h3', '', `#${b.id} ${b.destination}`),
      el('span', `badge ${b.status}`, b.status === 'pending' ? 'Pending approval' : b.status),
      el('p', 'meta', `${b.name} · ${b.travelers} traveler(s) · departs ${b.depart_date}`),
      el('p', 'price', `Total ${money(b.total)}`),
      actions);
    return item;
  }));
}
