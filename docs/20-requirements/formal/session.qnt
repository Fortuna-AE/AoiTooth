// Session of one device, as the behaviour prototype (prototype/behavior/index.html) implements it.
// Requirement IDs refer to docs/20-requirements/requirements.md.
//
// Scope: connect, auto-reconnect, give-up, user disconnect, the read-only state, OTA up to the reboot,
// and the ota_status subscription that OTA adds for itself. Values, charts and logs are out of scope.
module session {

  // ---- types and constants ----

  type Phase = Idle | Connecting | Connected | Reconnecting | Lost
  // OTA as far as it touches the session: transferring, waiting for the reboot, or not running.
  type Ota = OtaNone | OtaRunning | OtaRebooting

  pure val MAX_RETRY = 3  // REQ-CON-020

  // ---- state ----

  var phase: Phase
  var secure: bool        // security_probe Read succeeded (REQ-CON-010)
  var attempts: int       // auto-reconnect attempts since the last unintended disconnect
  var ota: Ota
  var subOta: bool        // ota_status is subscribed
  var prefOta: bool       // remembered Notify choice for ota_status (REQ-DIA-033)
  var otaAddedSub: bool   // OTA subscribed ota_status for itself (REQ-DIA-034)
  var lastAction: str     // name of the step taken, to make traces readable

  // ---- helpers ----

  val otaActive = ota != OtaNone                       // REQ-OTA-010
  val canWrite = phase == Connected and secure         // REQ-CON-011, REQ-WRT-002

  // ---- initial state ----

  action init = all {
    phase' = Idle, secure' = false, attempts' = 0, ota' = OtaNone,
    subOta' = false, prefOta' = false, otaAddedSub' = false, lastAction' = "init",
  }

  // ---- user actions ----

  // REQ-CON-004: the user presses 「接続」.
  action userConnect = all {
    phase == Idle,
    phase' = Connecting, secure' = false, attempts' = 0, ota' = ota,
    subOta' = subOta, prefOta' = prefOta, otaAddedSub' = otaAddedSub, lastAction' = "userConnect",
  }

  // REQ-CON-024: 「切断」 / 「閉じる」 end the session; not allowed while OTA runs.
  action userDisconnect = all {
    phase != Idle, not(otaActive),
    phase' = Idle, secure' = false, attempts' = 0, ota' = OtaNone,
    subOta' = false, prefOta' = prefOta, otaAddedSub' = false, lastAction' = "userDisconnect",
  }

  // REQ-CON-021: 「再接続」 after giving up starts a new round of attempts.
  action userReconnect = all {
    phase == Lost,
    phase' = Reconnecting, secure' = false, attempts' = 0, ota' = ota,
    subOta' = subOta, prefOta' = prefOta, otaAddedSub' = otaAddedSub, lastAction' = "userReconnect",
  }

  // REQ-CON-013: reading security_probe again may establish encryption.
  action userReadProbe = all {
    phase == Connected, not(secure),
    nondet ok = Set(true, false).oneOf()
    all {
      phase' = phase, secure' = ok, attempts' = attempts, ota' = ota,
      subOta' = subOta, prefOta' = prefOta, otaAddedSub' = otaAddedSub, lastAction' = "userReadProbe",
    },
  }

  // REQ-DIA-031, REQ-DIA-033: toggling Notify on the ota_status row also updates the remembered choice.
  // REQ-DIA-036: not allowed while OTA runs, since OTA reports its progress by this Notify.
  action userToggleOtaNotify = all {
    phase == Connected, not(otaActive),
    phase' = phase, secure' = secure, attempts' = attempts, ota' = ota,
    subOta' = not(subOta), prefOta' = not(subOta), otaAddedSub' = otaAddedSub, lastAction' = "userToggleOtaNotify",
  }

  // REQ-OTA-010, REQ-DIA-034: Start OTA needs write access and subscribes ota_status if needed.
  action userStartOta = all {
    canWrite, not(otaActive),
    phase' = phase, secure' = secure, attempts' = attempts, ota' = OtaRunning,
    subOta' = true, prefOta' = prefOta, otaAddedSub' = not(subOta), lastAction' = "userStartOta",
  }

  // ---- environment: the device and the radio ----

  // First connection: succeeds (with or without encryption) or fails back to Idle.
  action connectDone = all {
    phase == Connecting,
    nondet ok = Set(true, false).oneOf()
    all {
      phase' = Connected, secure' = ok, attempts' = 0, ota' = ota,
      subOta' = prefOta, prefOta' = prefOta, otaAddedSub' = false, lastAction' = "connectDone",
    },
  }
  action connectFailed = all {
    phase == Connecting,
    phase' = Idle, secure' = false, attempts' = 0, ota' = ota,
    subOta' = subOta, prefOta' = prefOta, otaAddedSub' = otaAddedSub, lastAction' = "connectFailed",
  }

  // REQ-CON-020: an unintended disconnect (out of range, factory_reset reboot, drop during OTA transfer).
  // A drop during the transfer fails the OTA and gives the subscription back (REQ-OTA-009, REQ-DIA-034).
  action linkLost = all {
    phase == Connected, ota != OtaRebooting,
    phase' = Reconnecting, secure' = false, attempts' = 0, ota' = OtaNone,
    subOta' = if (ota == OtaRunning and otaAddedSub) prefOta else subOta,
    prefOta' = prefOta, otaAddedSub' = false, lastAction' = "linkLost",
  }

  // REQ-CON-020, REQ-CON-021: one auto-reconnect attempt; the third failure gives up.
  // Not used for the OTA reboot, which reconnects on its own (REQ-OTA-006).
  action reconnectOk = all {
    phase == Reconnecting, ota != OtaRebooting, attempts < MAX_RETRY,
    nondet ok = Set(true, false).oneOf()
    all {
      phase' = Connected, secure' = ok, attempts' = attempts + 1, ota' = ota,
      subOta' = subOta, prefOta' = prefOta, otaAddedSub' = otaAddedSub, lastAction' = "reconnectOk",
    },
  }
  action reconnectFailed = all {
    phase == Reconnecting, ota != OtaRebooting, attempts < MAX_RETRY,
    phase' = if (attempts + 1 == MAX_RETRY) Lost else Reconnecting,
    secure' = false, attempts' = attempts + 1, ota' = ota,
    subOta' = subOta, prefOta' = prefOta, otaAddedSub' = otaAddedSub, lastAction' = "reconnectFailed",
  }

  // OTA transfer ends: the device rejects the image (ERROR) or accepts it and reboots (SUCCESS).
  action otaVerifyFailed = all {
    ota == OtaRunning, phase == Connected,
    phase' = phase, secure' = secure, attempts' = attempts, ota' = OtaNone,
    subOta' = if (otaAddedSub) prefOta else subOta, prefOta' = prefOta, otaAddedSub' = false,
    lastAction' = "otaVerifyFailed",
  }
  // 「Cancel」 or a refused Write ends the transfer while the link stays up.
  action otaAborted = all {
    ota == OtaRunning, phase == Connected,
    phase' = phase, secure' = secure, attempts' = attempts, ota' = OtaNone,
    subOta' = if (otaAddedSub) prefOta else subOta, prefOta' = prefOta, otaAddedSub' = false,
    lastAction' = "otaAborted",
  }
  action otaRebootStarts = all {
    ota == OtaRunning, phase == Connected,
    phase' = Reconnecting, secure' = false, attempts' = 0, ota' = OtaRebooting,
    subOta' = subOta, prefOta' = prefOta, otaAddedSub' = otaAddedSub, lastAction' = "otaRebootStarts",
  }
  // REQ-OTA-006, REQ-OTA-007: the device comes back and the version check ends the OTA.
  action otaRebootFound = all {
    ota == OtaRebooting,
    nondet ok = Set(true, false).oneOf()
    all {
      phase' = Connected, secure' = ok, attempts' = 0, ota' = OtaNone,
      subOta' = if (otaAddedSub) prefOta else subOta, prefOta' = prefOta, otaAddedSub' = false,
      lastAction' = "otaRebootFound",
    },
  }
  // REQ-OTA-008: the device does not come back within 30 s. The subscription goes back as well (REQ-DIA-034).
  action otaRebootLost = all {
    ota == OtaRebooting,
    phase' = Lost, secure' = false, attempts' = attempts, ota' = OtaNone,
    subOta' = if (otaAddedSub) prefOta else subOta, prefOta' = prefOta, otaAddedSub' = false,
    lastAction' = "otaRebootLost",
  }

  action step = any {
    userConnect, userDisconnect, userReconnect, userReadProbe, userToggleOtaNotify, userStartOta,
    connectDone, connectFailed, linkLost, reconnectOk, reconnectFailed,
    otaVerifyFailed, otaAborted, otaRebootStarts, otaRebootFound, otaRebootLost,
  }

  // ---- properties ----

  // REQ-CON-020: one disconnect never leads to more than three automatic attempts.
  val invRetryBound = attempts <= MAX_RETRY

  // REQ-OTA-010: OTA only runs inside a session that is still alive.
  val invOtaNeedsSession = otaActive implies (phase == Connected or phase == Reconnecting)

  // REQ-DIA-034: while the transfer runs, ota_status must be subscribed (progress comes by Notify).
  val invOtaSubscribedWhileRunning = ota == OtaRunning implies subOta

  // REQ-DIA-034: once OTA is over and the device is connected, the subscription is what the user chose.
  val invSubRestoredAfterOta = (ota == OtaNone and phase == Connected) implies subOta == prefOta

  val invAll = and {
    invRetryBound, invOtaNeedsSession, invOtaSubscribedWhileRunning, invSubRestoredAfterOta,
  }
}
