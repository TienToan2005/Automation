// Khung "Lịch được phép ra vào": userId = null là lịch chung cho mọi sinh viên, ngược lại là lịch riêng của một người.
const DAY_NAMES = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"];

function setupSchedules(box, userId) {
  const personal = userId !== null;
  box.innerHTML = `
    <h2>${personal ? "Lịch ra vào riêng" : "Lịch ra vào chung (mọi sinh viên)"}</h2>
    <p class="muted">${personal
      ? "Có lịch riêng thì chỉ xét lịch riêng. Để trống: dùng lịch chung."
      : "Áp dụng cho sinh viên không có lịch riêng. Để trống: vào được mọi lúc. Admin không bị giới hạn."}</p>
    <table><tbody></tbody></table>
    <form style="margin-top:12px">
      <div class="row">${DAY_NAMES.map((n, i) => `<label style="flex-direction:row;align-items:center;gap:4px">
        <input type="checkbox" name="day" value="${i}" ${i < 5 ? "checked" : ""}>${n}</label>`).join("")}</div>
      <div class="row">
        <label>Từ giờ<input type="time" name="start_time" value="08:00" required></label>
        <label>Đến giờ<input type="time" name="end_time" value="17:00" required></label>
        <label>Từ ngày (tùy chọn)<input type="date" name="valid_from"></label>
        <label>Đến ngày (tùy chọn)<input type="date" name="valid_to"></label>
        <button type="submit">Thêm khung giờ</button>
      </div>
    </form>`;
  const rows = box.querySelector("tbody"), form = box.querySelector("form");

  async function load() {
    const list = await api(`/api/v1/schedules${personal ? `?user_id=${userId}` : ""}`);
    rows.innerHTML = list.length ? list.map(r => `<tr>
      <td>${r.weekdays.map(d => DAY_NAMES[d]).join(", ")}</td>
      <td>${esc(r.start_time)} - ${esc(r.end_time)}${r.end_time < r.start_time ? " (qua đêm)" : ""}</td>
      <td class="muted">${r.valid_from ? "từ " + esc(r.valid_from) : ""} ${r.valid_to ? "đến " + esc(r.valid_to) : ""}</td>
      <td><button type="button" class="danger small" data-id="${r.id}">Xóa</button></td></tr>`).join("")
      : '<tr><td class="muted">Chưa có khung giờ nào</td></tr>';
  }

  rows.onclick = async e => {
    const id = e.target.dataset.id;
    if (!id || !confirm("Xóa khung giờ này?")) return;
    try { await api(`/api/v1/schedules/${id}`, { method: "DELETE" }); toast("Đã xóa khung giờ"); load(); } catch (err) { toast(err.message, true); }
  };
  form.onsubmit = async e => {
    e.preventDefault();
    const f = new FormData(form);
    const body = {
      user_id: userId, weekdays: f.getAll("day").map(Number), start_time: f.get("start_time"), end_time: f.get("end_time"),
      valid_from: f.get("valid_from") || null, valid_to: f.get("valid_to") || null
    };
    if (!body.weekdays.length) return toast("Chọn ít nhất một ngày trong tuần", true);
    try { await api("/api/v1/schedules", { method: "POST", body }); toast("Đã thêm khung giờ"); load(); } catch (err) { toast(err.message, true); }
  };
  load();
}
