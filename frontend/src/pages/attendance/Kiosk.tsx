import { useEffect, useRef, useState } from 'react'
import * as faceapi from 'face-api.js'
import axios, { isAxiosError } from 'axios'
import { CheckCircle, LogIn, LogOut, AlertCircle, Camera, RefreshCw, Clock } from 'lucide-react'
import { APP_NAME } from '@/lib/branding'
import { apiError } from '@/lib/apiError'

type KioskState = 'not_activated' | 'loading_models' | 'starting_camera' | 'scanning' | 'verifying' | 'result' | 'no_match' | 'camera_error' | 'model_error'

interface VerifyResult {
  match: boolean
  employee_name?: string
  employee_number?: string
  action?: 'CHECK_IN' | 'CHECK_OUT' | 'ALREADY_CHECKED_IN' | 'ALREADY_COMPLETE'
  check_in?: string
  check_out?: string
  message?: string
}

const MODELS_URL = `${import.meta.env.BASE_URL}models`
// Frontend and backend are separate services on Render — never post to a relative URL.
const API_BASE = import.meta.env.VITE_API_URL || '/api/v1'
const RESULT_DISPLAY_MS = 4000
const NO_MATCH_DISPLAY_MS = 2500
// Proves to the server that HR set this device up; it can only record attendance.
const TOKEN_KEY = 'kiosk_token'
const DEBOUNCE_DETECT_MS = 1200  // wait for stable face before calling API

export default function Kiosk() {
  const videoRef = useRef<HTMLVideoElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const detectLoopRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const lastFaceAtRef = useRef<number>(0)
  const verifyingRef = useRef(false)

  const [kioskState, setKioskState] = useState<KioskState>(
    () => localStorage.getItem(TOKEN_KEY) ? 'loading_models' : 'not_activated')
  const [result, setResult] = useState<VerifyResult | null>(null)
  const [clock, setClock] = useState(new Date())
  const [faceBox, setFaceBox] = useState<faceapi.Box | null>(null)

  // Live clock
  useEffect(() => {
    const t = setInterval(() => setClock(new Date()), 1000)
    return () => clearInterval(t)
  }, [])

  async function initKiosk() {
    // Load models
    try {
      await Promise.all([
        faceapi.nets.ssdMobilenetv1.loadFromUri(MODELS_URL),
        faceapi.nets.faceLandmark68Net.loadFromUri(MODELS_URL),
        faceapi.nets.faceRecognitionNet.loadFromUri(MODELS_URL),
      ])
    } catch {
      setKioskState('model_error')
      return
    }

    // Start camera
    setKioskState('starting_camera')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: 'user' },
      })
      streamRef.current = stream
      if (videoRef.current) {
        videoRef.current.srcObject = stream
        await videoRef.current.play()
      }
      setKioskState('scanning')
      startDetectionLoop()
    } catch {
      setKioskState('camera_error')
    }
  }

  function teardown() {
    if (detectLoopRef.current) clearInterval(detectLoopRef.current)
    streamRef.current?.getTracks().forEach(t => t.stop())
  }

  function startDetectionLoop() {
    detectLoopRef.current = setInterval(async () => {
      const video = videoRef.current
      const canvas = canvasRef.current
      if (!video || !canvas || video.readyState < 3 || video.videoWidth === 0 || video.paused || verifyingRef.current) return

      const detection = await faceapi
        .detectSingleFace(video, new faceapi.SsdMobilenetv1Options({ minConfidence: 0.3 }))

      const ctx = canvas.getContext('2d')!
      ctx.clearRect(0, 0, canvas.width, canvas.height)

      if (!detection) {
        lastFaceAtRef.current = 0
        setFaceBox(null)
        return
      }

      // Draw tracking box
      const box = detection.box
      setFaceBox(box)
      faceapi.matchDimensions(canvas, { width: video.videoWidth, height: video.videoHeight })
      const now = Date.now()
      const stable = lastFaceAtRef.current !== 0 && (now - lastFaceAtRef.current) >= DEBOUNCE_DETECT_MS

      // Draw box: green when stable, white when still detecting
      ctx.strokeStyle = stable ? '#22c55e' : '#ffffff'
      ctx.lineWidth = 3
      ctx.shadowColor = ctx.strokeStyle
      ctx.shadowBlur = 8
      ctx.strokeRect(box.x, box.y, box.width, box.height)
      ctx.shadowBlur = 0

      if (lastFaceAtRef.current === 0) lastFaceAtRef.current = now

      if (stable) {
        triggerVerify(video)
      }
    }, 250)
  }

  async function triggerVerify(video: HTMLVideoElement) {
    if (verifyingRef.current) return
    verifyingRef.current = true
    lastFaceAtRef.current = 0
    setKioskState('verifying')

    try {
      const detection = await faceapi
        .detectSingleFace(video, new faceapi.SsdMobilenetv1Options({ minConfidence: 0.3 }))
        .withFaceLandmarks()
        .withFaceDescriptor()

      if (!detection) {
        verifyingRef.current = false
        setKioskState('scanning')
        return
      }

      const descriptor = Array.from(detection.descriptor)
      const { data } = await axios.post<VerifyResult>(`${API_BASE}/attendance/verify/`, {
        descriptor, kiosk_token: localStorage.getItem(TOKEN_KEY),
      })

      setResult(data)
      setKioskState(data.match ? 'result' : 'no_match')

      const delay = data.match ? RESULT_DISPLAY_MS : NO_MATCH_DISPLAY_MS
      setTimeout(() => {
        setResult(null)
        setFaceBox(null)
        verifyingRef.current = false
        setKioskState('scanning')
      }, delay)
    } catch (err) {
      verifyingRef.current = false
      if (isAxiosError(err) && err.response?.data?.code === 'kiosk_not_activated') {
        localStorage.removeItem(TOKEN_KEY)
        setKioskState('not_activated')
      } else {
        setKioskState('scanning')
      }
    }
  }

  const activated = kioskState !== 'not_activated'
  useEffect(() => {
    if (!activated) return
    // Its state changes only come after the face models have loaded.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    initKiosk()
    return () => teardown()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- start once per activation
  }, [activated])

  const timeStr = clock.toLocaleTimeString('en-MY', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true })
  const dateStr = clock.toLocaleDateString('en-MY', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })

  return (
    <div className="min-h-screen bg-gray-950 text-white flex flex-col select-none">
      {/* Header bar */}
      <div className="flex items-center justify-between gap-3 px-4 sm:px-8 py-4 bg-gray-900 border-b border-gray-800">
        <div className="flex flex-wrap items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-orange-600 flex items-center justify-center">
            <Camera size={16} className="text-white" />
          </div>
          <div>
            <p className="font-bold text-white leading-none">{APP_NAME}</p>
            <p className="text-[10px] text-gray-400 mt-0.5">Facial Attendance Kiosk</p>
          </div>
        </div>
        <div className="text-right">
          <p className="text-2xl font-mono font-bold text-white">{timeStr}</p>
          <p className="text-sm text-gray-400">{dateStr}</p>
        </div>
      </div>

      {/* Main content */}
      <div className="flex-1 flex flex-col items-center justify-center gap-6 p-4 sm:p-8">

        {!activated && (
          <ActivateKiosk onActivated={token => {
            localStorage.setItem(TOKEN_KEY, token)
            setKioskState('loading_models')
          }} />
        )}

        {/* Loading states */}
        {(kioskState === 'loading_models' || kioskState === 'starting_camera') && (
          <div className="flex flex-col items-center gap-4 text-center">
            <RefreshCw size={48} className="animate-spin text-orange-400" />
            <p className="text-xl font-medium text-gray-300">
              {kioskState === 'loading_models' ? 'Loading face recognition…' : 'Starting camera…'}
            </p>
          </div>
        )}

        {kioskState === 'model_error' && (
          <div className="flex flex-col items-center gap-4 text-center max-w-md">
            <AlertCircle size={48} className="text-red-400" />
            <p className="text-xl font-medium text-red-300">Failed to load face models</p>
            <p className="text-sm text-gray-400">Ensure the /models directory is accessible and reload the page.</p>
          </div>
        )}

        {kioskState === 'camera_error' && (
          <div className="flex flex-col items-center gap-4 text-center max-w-md">
            <AlertCircle size={48} className="text-red-400" />
            <p className="text-xl font-medium text-red-300">Camera unavailable</p>
            <p className="text-sm text-gray-400">Allow camera access and reload the page.</p>
          </div>
        )}

        {/* Camera + overlay — ALWAYS in the DOM so videoRef exists when the stream
            is attached (during 'starting_camera'). Visibility toggled via CSS only. */}
        {(() => {
          const cameraVisible = kioskState === 'scanning' || kioskState === 'verifying' || kioskState === 'result' || kioskState === 'no_match'
          return (
          <div className={cameraVisible ? 'flex flex-col items-center gap-6 w-full max-w-2xl' : 'hidden'}>
            {/* Video frame */}
            <div className="relative rounded-2xl overflow-hidden bg-gray-900 shadow-2xl border-2 border-gray-700 w-full">
              <video
                ref={videoRef}
                muted
                playsInline
                className="block w-full"
                style={{ maxHeight: '60vh', objectFit: 'cover' }}
              />
              <canvas
                ref={canvasRef}
                className="absolute inset-0 w-full h-full pointer-events-none"
                style={{ objectFit: 'cover' }}
              />

              {/* Verifying spinner overlay */}
              {kioskState === 'verifying' && (
                <div className="absolute inset-0 bg-black/40 flex items-center justify-center">
                  <div className="flex flex-col items-center gap-3">
                    <RefreshCw size={36} className="animate-spin text-white" />
                    <p className="text-white font-medium">Identifying…</p>
                  </div>
                </div>
              )}
            </div>

            {/* Status message */}
            {kioskState === 'scanning' && (
              <div className="text-center">
                <p className="text-lg text-gray-300">
                  {faceBox ? 'Face detected — hold still…' : 'Position your face in the frame'}
                </p>
                <p className="text-sm text-gray-500 mt-1">Check-in and check-out are recorded automatically</p>
              </div>
            )}

            {/* Result card */}
            {kioskState === 'result' && result?.match && (
              <div className={`w-full rounded-2xl p-6 flex items-center gap-5 shadow-xl ${
                result.action === 'CHECK_IN' ? 'bg-green-900/80 border-2 border-green-500' :
                result.action === 'CHECK_OUT' ? 'bg-orange-900/80 border-2 border-orange-500' :
                'bg-gray-800 border-2 border-gray-600'
              }`}>
                <div className={`flex-shrink-0 w-16 h-16 rounded-full flex items-center justify-center ${
                  result.action === 'CHECK_IN' ? 'bg-green-500' :
                  result.action === 'CHECK_OUT' ? 'bg-orange-500' : 'bg-gray-600'
                }`}>
                  {result.action === 'CHECK_IN' ? <LogIn size={32} className="text-white" /> :
                   result.action === 'CHECK_OUT' ? <LogOut size={32} className="text-white" /> :
                   <CheckCircle size={32} className="text-white" />}
                </div>
                <div className="flex-1">
                  <p className="text-3xl font-bold text-white">{result.employee_name}</p>
                  <p className="text-sm text-gray-300 mt-0.5">{result.employee_number}</p>
                  <p className={`text-lg font-semibold mt-2 ${
                    result.action === 'CHECK_IN' ? 'text-green-300' :
                    result.action === 'CHECK_OUT' ? 'text-orange-300' : 'text-gray-300'
                  }`}>
                    {result.action === 'CHECK_IN' && `✓ Checked in at ${result.check_in}`}
                    {result.action === 'CHECK_OUT' && `✓ Checked out at ${result.check_out}`}
                    {result.action === 'ALREADY_CHECKED_IN' && `Already checked in at ${result.check_in}`}
                    {result.action === 'ALREADY_COMPLETE' && 'Already checked in and out today'}
                  </p>
                  {result.action === 'CHECK_OUT' && result.check_in && (
                    <p className="text-sm text-orange-200 mt-0.5">Check-in was at {result.check_in}</p>
                  )}
                </div>
              </div>
            )}

            {/* No match card */}
            {kioskState === 'no_match' && (
              <div className="w-full rounded-2xl p-6 flex items-center gap-5 bg-red-900/80 border-2 border-red-500 shadow-xl">
                <div className="flex-shrink-0 w-16 h-16 rounded-full bg-red-500 flex items-center justify-center">
                  <AlertCircle size={32} className="text-white" />
                </div>
                <div>
                  <p className="text-2xl font-bold text-white">Face Not Recognised</p>
                  <p className="text-sm text-red-200 mt-1">Please see HR to register your face for attendance.</p>
                </div>
              </div>
            )}

            {/* Scan hint with clock icon when stable */}
            {kioskState === 'scanning' && !faceBox && (
              <div className="flex items-center gap-2 text-gray-500 text-sm">
                <Clock size={14} />
                <span>Ready to scan</span>
              </div>
            )}
          </div>
          )
        })()}
      </div>
    </div>
  )
}

/** HR signs in once per device. Their login is used for this one call and never stored. */
function ActivateKiosk({ onActivated }: { onActivated: (token: string) => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [device, setDevice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function activate(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const { data: session } = await axios.post(`${API_BASE}/auth/login/`, { username, password })
      const headers = { Authorization: `Bearer ${session.access}` }
      const { data } = await axios.post(`${API_BASE}/attendance/kiosk/activate/`, { device }, { headers })
      axios.post(`${API_BASE}/auth/logout/`, { refresh: session.refresh }, { headers }).catch(() => {})
      onActivated(data.kiosk_token)
    } catch (err) {
      setError(apiError(err, 'Could not activate this kiosk. Check the connection and try again.'))
      setBusy(false)
    }
  }

  const field = 'w-full px-4 py-3 rounded-lg bg-gray-800 border border-gray-700 text-white placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-orange-500'
  return (
    <form onSubmit={activate} className="w-full max-w-sm space-y-4">
      <div className="text-center">
        <p className="text-xl font-semibold text-white">Activate this kiosk</p>
        <p className="text-sm text-gray-400 mt-1">An HR user signs in once to let this device record attendance.</p>
      </div>
      <input className={field} aria-label="Device name" placeholder="Device name, e.g. Main lobby" value={device} onChange={e => setDevice(e.target.value)} required />
      <input className={field} aria-label="HR username" placeholder="HR username" autoComplete="off" value={username} onChange={e => setUsername(e.target.value)} required />
      <input className={field} aria-label="Password" placeholder="Password" type="password" autoComplete="off" value={password} onChange={e => setPassword(e.target.value)} required />
      {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
      <button type="submit" disabled={busy} className="w-full py-3 rounded-lg bg-orange-600 hover:bg-orange-700 font-semibold disabled:opacity-50">
        {busy ? 'Activating…' : 'Activate'}
      </button>
    </form>
  )
}
