// api.js - the ONLY file that talks HTTP. Other modules call these functions.
async function request(method, url, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  const data = response.status === 204 ? null : await response.json(); // 204 = no body
  if (!response.ok) {
    // Turn server errors (4xx/5xx) into a JavaScript error that carries the server's details.
    throw Object.assign(new Error(data.message), { status: response.status, data });
  }
  return data;
}

export const getTrips = () => request('GET', '/api/trips');
export const getBookings = (email) => request('GET', `/api/bookings?email=${encodeURIComponent(email)}`);
export const createBooking = (payload) => request('POST', '/api/bookings', payload);
export const cancelBooking = (id, email) => request('PATCH', `/api/bookings/${id}`, { status: 'cancelled', email });
export const deleteBooking = (id, email) => request('DELETE', `/api/bookings/${id}?email=${encodeURIComponent(email)}`);
