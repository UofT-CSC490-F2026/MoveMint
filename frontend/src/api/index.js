// The one place screens get data from. Real calls (api/http.js) or, in mock mode, the same calls answered
// in the browser (mocks/api.js). USE_MOCKS is fixed when the app is built, so a production build
// (VITE_USE_MOCKS=false) leaves the whole mock side out; npm run check:bundle checks that.
import * as http from "@/api/http.js";
import * as mock from "@/mocks/api.js";

export { ApiError, browserTimeZone, setSignedOutHandler } from "@/api/core.js";
export { recordingBody } from "@/api/http.js";

// Read here directly, not from config.js: Vite writes the value in before bundling, so the bundler sees
// "false" !== "false" and leaves src/mocks/ out. Through an import it only learns that too late, and the
// mock data's top-level code stays in the bundle. Keep this the same test as config.js's USE_MOCKS.
const api = import.meta.env.VITE_USE_MOCKS !== "false" ? mock : http;

export const getToday = api.getToday;
export const saveExerciseResult = api.saveExerciseResult;
export const reportFall = api.reportFall;
export const reportUnwell = api.reportUnwell;
export const uploadSession = api.uploadSession;
export const prepareCoaching = api.prepareCoaching;
export const streamCoaching = api.streamCoaching;
export const getTimeZone = api.getTimeZone;
export const setTimeZone = api.setTimeZone;
export const getEmergencyContact = api.getEmergencyContact;
export const saveEmergencyContact = api.saveEmergencyContact;
export const removeEmergencyContact = api.removeEmergencyContact;
export const getProgress = api.getProgress;
export const setMyName = api.setMyName;
export const getMe = api.getMe;
export const lookupInvite = api.lookupInvite;
export const redeemReferralCode = api.redeemReferralCode;
export const signUpPatient = api.signUpPatient;
export const signUpFree = api.signUpFree;
export const setTrainingConsent = api.setTrainingConsent;
export const listPatients = api.listPatients;
export const previewBulkReminders = api.previewBulkReminders;
export const sendBulkReminders = api.sendBulkReminders;
export const acknowledgeUnwellReport = api.acknowledgeUnwellReport;
export const getExerciseTrends = api.getExerciseTrends;
export const getPatientDetail = api.getPatientDetail;
export const getBaselines = api.getBaselines;
export const uploadBaselineSession = api.uploadBaselineSession;
export const approveBaseline = api.approveBaseline;
export const savePlan = api.savePlan;
export const addNote = api.addNote;
export const listReferralCodes = api.listReferralCodes;
export const createReferralCode = api.createReferralCode;
export const createInvite = api.createInvite;
export const resendInvite = api.resendInvite;
export const expireReferralCode = api.expireReferralCode;
export const getPatientAudit = api.getPatientAudit;
export const getMyAudit = api.getMyAudit;
export const getReminder = api.getReminder;
export const saveReminder = api.saveReminder;
export const setPatientStatus = api.setPatientStatus;
export const listClinicians = api.listClinicians;
export const transferPatient = api.transferPatient;
export const exportMyData = api.exportMyData;
export const deleteMyAccount = api.deleteMyAccount;
export const saveDisplaySettings = api.saveDisplaySettings;
export const getAlertEmail = api.getAlertEmail;
export const setAlertEmail = api.setAlertEmail;
export const getMyBirthYear = api.getMyBirthYear;
export const setMyBirthYear = api.setMyBirthYear;
export const setPatientBirthYear = api.setPatientBirthYear;
export const getSpeechAudio = api.getSpeechAudio;
export const getMyClinic = api.getMyClinic;
export const listClinicMembers = api.listClinicMembers;
export const changeMemberRole = api.changeMemberRole;
export const removeClinicMember = api.removeClinicMember;
export const listClinicianInvites = api.listClinicianInvites;
export const inviteClinician = api.inviteClinician;
export const resendClinicianInvite = api.resendClinicianInvite;
export const cancelClinicianInvite = api.cancelClinicianInvite;
export const getMyClinicianInvite = api.getMyClinicianInvite;
export const acceptClinicianInvite = api.acceptClinicianInvite;
export const getCareTeam = api.getCareTeam;
export const setCareTeam = api.setCareTeam;
export const joinCareTeam = api.joinCareTeam;
export const getMyCareTeam = api.getMyCareTeam;
