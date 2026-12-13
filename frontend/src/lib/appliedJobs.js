export const APPLIED_STATUSES = [['applied','Applied'],['interview_invited','Interviewing'],['offer','Offer Received'],['rejected','Rejected'],['withdrawn','Archive']];
export function applicationStatus(item) {
  const status = item.tracker_status === 'email_confirmed' ? 'applied' : item.tracker_status;
  return APPLIED_STATUSES.some(([value]) => value === status) ? status : 'applied';
}
export function appliedDate(item) {
  const value = item.application_date || item.placed_in_tracker_at || '';
  return value && Number.isFinite(Date.parse(value)) ? value : '';
}
export function csvApplications(items) {
  const cell = value => `"${String(value ?? '').replace(/^[\t\r\n ]*([=+@-])/,"'$1").replaceAll('"','""')}"`;
  return [['Company','Job title','Location','Applied on','Status','Job URL'],...items.map(item => [item.company,item.title,item.location,appliedDate(item),APPLIED_STATUSES.find(([value]) => value === applicationStatus(item))[1],item.apply_link])].map(row => row.map(cell).join(',')).join('\r\n');
}
