"""
Hand Gesture Control System
Author: Your Name
Description: Control your computer using hand gestures via webcam
"""

import cv2
import mediapipe as mp
import pyautogui
import math
import numpy as np
import screen_brightness_control as sbc
import time

from ctypes import POINTER, cast
from comtypes import CLSCTX_ALL
from pycaw.pycaw import IAudioEndpointVolume
from pycaw.utils import AudioUtilities
from pycaw.constants import EDataFlow, ERole

# ==================== CONFIGURATION ====================
CAMERA_INDEX = 0
FRAME_WIDTH = 640
FRAME_HEIGHT = 480

# Detection thresholds
MIN_DETECTION_CONFIDENCE = 0.7
MIN_TRACKING_CONFIDENCE = 0.5

# Gesture thresholds
PINCH_THRESHOLD = 40
PINCH_CONTROL_THRESHOLD = 60
CLICK_THRESHOLD = 35

# Smoothing
CURSOR_SMOOTHING = 0.1

# Exit gesture hold time
EXIT_HOLD_TIME = 2.0

# ==================== SETUP ====================
pyautogui.FAILSAFE = False
screen_w, screen_h = pyautogui.size()

# MediaPipe Hands
mp_hands = mp.solutions.hands
hands = mp_hands.Hands(
    static_image_mode=False,
    max_num_hands=1,
    min_detection_confidence=MIN_DETECTION_CONFIDENCE,
    min_tracking_confidence=MIN_TRACKING_CONFIDENCE
)
draw = mp.solutions.drawing_utils

# ==================== AUDIO SETUP ====================
try:
    devices = AudioUtilities.GetDeviceEnumerator()
    default_device = devices.GetDefaultAudioEndpoint(
        EDataFlow.eRender.value, 
        ERole.eMultimedia.value
    )
    interface = default_device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    volume = cast(interface, POINTER(IAudioEndpointVolume))
    vol_min, vol_max = volume.GetVolumeRange()[:2]
    volume_available = True
    print("✓ Volume control initialized")
except Exception as e:
    print(f"✗ Volume control unavailable: {e}")
    volume_available = False

# ==================== WEBCAM SETUP ====================
cap = cv2.VideoCapture(CAMERA_INDEX)
if not cap.isOpened():
    print("ERROR: Cannot access webcam!")
    exit()

cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
print("✓ Webcam initialized")

# ==================== STATE VARIABLES ====================
clicking = False
dragging = False
exit_gesture_time = 0
screenshot_cooldown = 0
last_scroll_time = 0
prev_cursor_x, prev_cursor_y = 0, 0

# FPS tracking
fps_time = time.time()
fps = 0

# ==================== HELPER FUNCTIONS ====================
def calculate_distance(p1, p2):
    """Calculate Euclidean distance between two points"""
    return math.hypot(p2[0] - p1[0], p2[1] - p1[1])

def is_finger_up(landmarks, tip_id, pip_id):
    """Check if a finger is extended (up)"""
    return landmarks[tip_id].y < landmarks[pip_id].y

def smooth_cursor(current_x, current_y, target_x, target_y, smoothing):
    """Apply smoothing to cursor movement"""
    smooth_x = current_x + (target_x - current_x) * smoothing
    smooth_y = current_y + (target_y - current_y) * smoothing
    return int(smooth_x), int(smooth_y)

def draw_info_panel(frame, status, fps):
    """Draw information panel on frame"""
    h, w = frame.shape[:2]
    
    # Semi-transparent background for text
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, 0), (w, 80), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.4, frame, 0.6, 0, frame)
    
    # Status text
    cv2.putText(frame, f"Status: {status}", (10, 25), 
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
    
    # FPS counter
    cv2.putText(frame, f"FPS: {fps}", (10, 50), 
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 0), 1)
    
    # Exit instruction
    cv2.putText(frame, "ESC or 4 fingers (hold 2s) to exit", (10, 70), 
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1)

# ==================== MAIN LOOP ====================
print("\n" + "="*60)
print(" HAND GESTURE CONTROL - READY")
print("="*60)
print("\n📋 GESTURE GUIDE:")
print("  • Index Finger          → Move Cursor")
print("  • Pinch (Thumb+Index)   → Click")
print("  • Pinch + Middle        → Drag")
print("  • Index + Middle        → Scroll (top=up, bottom=down)")
print("  • Pinch + Pinky         → Volume Control")
print("  • Pinch + Ring          → Brightness Control")
print("  • Thumb Only            → Screenshot")
print("  • 4 Fingers (hold 2s)   → Exit Program")
print("\n⌨️  Press ESC key to exit anytime")
print("="*60 + "\n")

try:
    while True:
        success, frame = cap.read()
        if not success:
            print("⚠ Error reading frame from webcam")
            break

        # Flip frame horizontally for mirror effect
        frame = cv2.flip(frame, 1)
        h, w, _ = frame.shape
        
        # Convert to RGB for MediaPipe
        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        result = hands.process(rgb_frame)

        # Calculate FPS
        current_time = time.time()
        fps = int(1 / (current_time - fps_time)) if (current_time - fps_time) > 0 else 0
        fps_time = current_time

        # Default status
        status = "No hand detected"
        
        if result.multi_hand_landmarks:
            for hand_landmarks in result.multi_hand_landmarks:
                lm = hand_landmarks.landmark

                # Get key landmark positions
                index_tip = (int(lm[8].x * w), int(lm[8].y * h))
                thumb_tip = (int(lm[4].x * w), int(lm[4].y * h))
                middle_tip = (int(lm[12].x * w), int(lm[12].y * h))
                
                # Calculate pinch distance
                pinch_dist = calculate_distance(index_tip, thumb_tip)

                # Detect which fingers are up
                index_up = is_finger_up(lm, 8, 6)
                middle_up = is_finger_up(lm, 12, 10)
                ring_up = is_finger_up(lm, 16, 14)
                pinky_up = is_finger_up(lm, 20, 18)
                
                # Thumb detection (horizontal check based on hand position)
                wrist_x = lm[0].x
                thumb_up = (lm[4].x < lm[3].x) if wrist_x < 0.5 else (lm[4].x > lm[3].x)

                fingers_up_count = sum([index_up, middle_up, ring_up, pinky_up])
                
                status = f"Hand Active | Fingers: {fingers_up_count}"

                # ============ GESTURE: EXIT (4 fingers, hold) ============
                if fingers_up_count == 4 and not thumb_up:
                    if exit_gesture_time == 0:
                        exit_gesture_time = time.time()
                    elif time.time() - exit_gesture_time >= EXIT_HOLD_TIME:
                        print("\n👋 Exiting program...")
                        break
                    remaining = EXIT_HOLD_TIME - (time.time() - exit_gesture_time)
                    status = f"⏰ EXITING IN: {remaining:.1f}s"
                else:
                    exit_gesture_time = 0

                # ============ GESTURE: CURSOR MOVEMENT ============
                if index_up:
                    # Map hand position to screen coordinates
                    target_x = np.interp(index_tip[0], [0, w], [0, screen_w])
                    target_y = np.interp(index_tip[1], [0, h], [0, screen_h])
                    
                    # Apply smoothing
                    if prev_cursor_x == 0:
                        prev_cursor_x, prev_cursor_y = target_x, target_y
                    
                    smooth_x, smooth_y = smooth_cursor(
                        prev_cursor_x, prev_cursor_y, 
                        target_x, target_y, 
                        CURSOR_SMOOTHING
                    )
                    
                    pyautogui.moveTo(smooth_x, smooth_y)
                    prev_cursor_x, prev_cursor_y = smooth_x, smooth_y

                # ============ GESTURE: CLICK ============
                if pinch_dist < CLICK_THRESHOLD and not middle_up and not ring_up and not pinky_up:
                    if not clicking:
                        pyautogui.click()
                        clicking = True
                        status = "🖱️ CLICK"
                else:
                    clicking = False

                # ============ GESTURE: DRAG ============
                if pinch_dist < PINCH_THRESHOLD and middle_up and not ring_up and not pinky_up:
                    if not dragging:
                        pyautogui.mouseDown()
                        dragging = True
                    status = "✊ DRAGGING"
                else:
                    if dragging:
                        pyautogui.mouseUp()
                        dragging = False

                # ============ GESTURE: SCROLL ============
                if index_up and middle_up and not ring_up and not pinky_up and pinch_dist > 50:
                    current_time = time.time()
                    if current_time - last_scroll_time > 0.1:  # Debounce
                        scroll_dir = "UP" if index_tip[1] < h // 2 else "DOWN"
                        scroll_amount = 3 if scroll_dir == "UP" else -3
                        pyautogui.scroll(scroll_amount)
                        status = f"📜 SCROLL {scroll_dir}"
                        last_scroll_time = current_time

                # ============ GESTURE: VOLUME CONTROL ============
                if pinch_dist < PINCH_CONTROL_THRESHOLD and pinky_up and volume_available and not middle_up:
                    vol_level = np.interp(pinch_dist, [20, 200], [vol_min, vol_max])
                    volume.SetMasterVolumeLevel(vol_level, None)
                    vol_percent = int(np.interp(vol_level, [vol_min, vol_max], [0, 100]))
                    status = f"🔊 VOLUME: {vol_percent}%"

                # ============ GESTURE: BRIGHTNESS CONTROL ============
                if pinch_dist < PINCH_CONTROL_THRESHOLD and ring_up and not pinky_up and not middle_up:
                    try:
                        brightness = int(np.interp(pinch_dist, [20, 200], [0, 100]))
                        sbc.set_brightness(brightness)
                        status = f"💡 BRIGHTNESS: {brightness}%"
                    except Exception:
                        status = "💡 BRIGHTNESS: Not Available"

                # ============ GESTURE: SCREENSHOT ============
                if thumb_up and not index_up and not middle_up and not ring_up and not pinky_up:
                    current_time = time.time()
                    if current_time - screenshot_cooldown > 2:  # 2 second cooldown
                        try:
                            timestamp = time.strftime("%Y%m%d_%H%M%S")
                            filename = f"screenshot_{timestamp}.png"
                            pyautogui.screenshot(filename)
                            print(f"📸 Screenshot saved: {filename}")
                            status = "📸 SCREENSHOT SAVED"
                            screenshot_cooldown = current_time
                        except Exception as e:
                            status = f"📸 SCREENSHOT FAILED"
                            print(f"Screenshot error: {e}")

                # ============ VISUAL FEEDBACK ============
                # Draw hand skeleton
                draw.draw_landmarks(frame, hand_landmarks, mp_hands.HAND_CONNECTIONS)
                
                # Draw fingertip markers
                cv2.circle(frame, index_tip, 8, (0, 255, 0), -1)  # Index - Green
                cv2.circle(frame, thumb_tip, 8, (255, 0, 0), -1)  # Thumb - Blue
                
                # Draw pinch line and distance
                if pinch_dist < PINCH_CONTROL_THRESHOLD:
                    cv2.line(frame, index_tip, thumb_tip, (255, 0, 255), 2)
                    mid_point = ((index_tip[0] + thumb_tip[0]) // 2, 
                                (index_tip[1] + thumb_tip[1]) // 2)
                    cv2.putText(frame, f"{int(pinch_dist)}", mid_point, 
                               cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)

        # Draw info panel
        draw_info_panel(frame, status, fps)
        
        # Display frame
        cv2.imshow("Hand Gesture Control", frame)
        
        # Check for ESC key
        if cv2.waitKey(1) & 0xFF == 27:
            print("\n⌨️  ESC pressed - Exiting...")
            break

except KeyboardInterrupt:
    print("\n⚠ Program interrupted by user")
except Exception as e:
    print(f"\n❌ Unexpected error: {e}")
finally:
    # Cleanup
    cap.release()
    cv2.destroyAllWindows()
    hands.close()
    print("\n✓ Cleanup completed")
    print("="*60)
    print(" Program ended successfully")
    print("="*60)