// Reads and changes Apple Calendar through EventKit. Run by osascript with one JSON argument.
// It only does what the argument says; NOVA's Python code decides whether that is allowed.
ObjC.import("EventKit");
ObjC.import("Foundation");

const text = (value) => (value && !value.isNil() ? ObjC.unwrap(value) || "" : "");
const stamp = (seconds) => $.NSDate.dateWithTimeIntervalSince1970(seconds);

function describe(event) {
  return {
    id: text(event.eventIdentifier),
    title: text(event.title),
    start: event.startDate.timeIntervalSince1970,
    end: event.endDate.timeIntervalSince1970,
    all_day: Boolean(event.allDay),
    location: text(event.location),
    notes: text(event.notes).slice(0, 2000),
    calendar: text(event.calendar.title),
    editable: Boolean(event.calendar.allowsContentModifications),
    guests: Boolean(event.hasAttendees),
    repeats: Boolean(event.hasRecurrenceRules),
  };
}

function allowed(store) {
  let status = $.EKEventStore.authorizationStatusForEntityType(0);
  if (status === 0) { // not asked yet: macOS shows its permission window
    let answered = false;
    const reply = () => { answered = true; };
    if (store.respondsToSelector("requestFullAccessToEventsWithCompletion:")) {
      store.requestFullAccessToEventsWithCompletion(reply);
    } else {
      store.requestAccessToEntityTypeCompletion(0, reply);
    }
    for (let i = 0; i < 600 && !answered; i++) {
      $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.1));
    }
    status = $.EKEventStore.authorizationStatusForEntityType(0);
  }
  return status === 3;
}

function between(store, from, to) {
  const found = store.eventsMatchingPredicate(
    store.predicateForEventsWithStartDateEndDateCalendars(stamp(from), stamp(to), $()));
  const events = [];
  for (let i = 0; found && !found.isNil() && i < found.count; i++) events.push(found.objectAtIndex(i));
  return events;
}

function run(argv) {
  const request = JSON.parse(argv[0]);
  if (request.action === "selftest") { // touches no calendar data and asks for nothing
    return JSON.stringify({ status: Number($.EKEventStore.authorizationStatusForEntityType(0)) });
  }
  const store = $.EKEventStore.alloc.init;
  if (!allowed(store)) return JSON.stringify({ error: "permission" });
  if (request.action === "access") return JSON.stringify({ ok: true });
  if (request.action === "list") {
    return JSON.stringify({ events: between(store, request.from, request.to).slice(0, 500).map(describe) });
  }
  let event;
  if (request.action === "create") {
    event = $.EKEvent.eventWithEventStore(store);
    event.calendar = store.defaultCalendarForNewEvents;
  } else {
    // A repeating event shares one id, so match the start time too.
    event = between(store, request.original_start - 60, request.original_start + 86400).find((e) =>
      text(e.eventIdentifier) === request.id && Math.abs(e.startDate.timeIntervalSince1970 - request.original_start) < 60);
    if (!event) return JSON.stringify({ error: "missing" });
  }
  const error = Ref();
  let ok;
  if (request.action === "cancel") {
    ok = store.removeEventSpanError(event, 0, error); // this occurrence only
  } else {
    event.title = $(request.title);
    event.startDate = stamp(request.start);
    event.endDate = stamp(request.end);
    event.location = $(request.location);
    event.notes = $(request.notes);
    ok = store.saveEventSpanError(event, 0, error);
  }
  return JSON.stringify(ok ? { ok: true } : { error: "refused" });
}
