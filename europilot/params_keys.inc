// Europilot params (EUROPILOT-75): textually included into the key map in
// openpilot/common/params_keys.h, so upstream holds one #include line.
    {"EuropilotCameraEasing", {PERSISTENT, BOOL}},  // opt-in: ease cruise near speed cameras
    {"EuropilotBumpEasing", {PERSISTENT, BOOL}},  // opt-in: ease cruise over speed bumps (OSM traffic_calming)
    {"EuropilotRoundaboutEasing", {PERSISTENT, BOOL}},  // opt-in: ease cruise approaching roundabouts
    {"EuropilotCurveEasing", {PERSISTENT, BOOL}},  // opt-in: ease cruise approaching sharp bends (MTSC)
    {"EuropilotComfortEasing", {PERSISTENT, BOOL}},  // opt-in: hold a comfort speed on calm residential roads (EUROPILOT-68)
    {"EuropilotConfidenceDM", {PERSISTENT, BOOL}},  // opt-in: relax attention timeouts when model confidence is high
    {"EuropilotHudStream", {PERSISTENT, BOOL}},  // opt-in: read-only status stream on the LAN for the phone/Android Auto (EUROPILOT-79)
