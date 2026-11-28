//! Window capture for the live preview panel.
//!
//! Each platform asks its own webview for a snapshot (WKWebView, WebKitGTK,
//! WebView2), so nothing passes through the window server and no screen recording
//! permission is involved. Completions are asynchronous on the main loop: `begin`
//! returns at once and fills `slot` (pinging `done`) when the image lands.

#[cfg(target_os = "macos")]
pub mod active {
    use std::sync::mpsc::Sender;
    use std::sync::{Arc, Mutex};

    use block2::RcBlock;
    use objc2::rc::Retained;
    use objc2::runtime::AnyObject;
    use objc2_app_kit::{
        NSBitmapImageFileType, NSBitmapImageRep, NSBitmapImageRepPropertyKey, NSImage,
    };
    use objc2_foundation::{NSDictionary, NSError};

    use super::base64_encode;
    use objc2_web_kit::WKSnapshotConfiguration;

    /// The snapshot outcome, exactly once per capture.
    pub type CaptureSlot = Arc<Mutex<Option<Result<String, String>>>>;

    const JPEG_QUALITY: f64 = 0.7;

    /// Ask WebKit for a JPEG snapshot of the webview. `slot` receives the base64
    /// JPEG (or the failure) and `done` is pinged when either happens.
    pub fn begin_webview_jpeg(webview: &wry::WebView, slot: CaptureSlot, done: Sender<()>) {
        use wry::WebViewExtMacOS;
        let webview = webview.webview();

        let slot_for_block = Arc::clone(&slot);
        let done_for_block = done.clone();
        let block = RcBlock::new(move |image: *mut NSImage, _error: *mut NSError| {
            let outcome = unsafe {
                match Retained::retain(image) {
                    Some(image) => encode_jpeg(&image).map(|bytes| base64_encode(&bytes)),
                    None => Err("the snapshot produced no image".to_string()),
                }
            };
            *slot_for_block.lock().expect("capture slot poisoned") = Some(outcome);
            let _ = done_for_block.send(());
        });
        unsafe {
            webview.takeSnapshotWithConfiguration_completionHandler(
                None::<&WKSnapshotConfiguration>,
                &block,
            );
        }
    }

    unsafe fn encode_jpeg(image: &NSImage) -> Result<Vec<u8>, String> {
        let Some(tiff) = image.TIFFRepresentation() else {
            return Err("snapshot TIFF representation failed".to_string());
        };
        let Some(rep) = NSBitmapImageRep::imageRepWithData(&tiff) else {
            return Err("snapshot bitmap decode failed".to_string());
        };
        let quality = objc2_foundation::NSNumber::numberWithDouble(JPEG_QUALITY);
        let quality_object: *const AnyObject = Retained::as_ptr(&quality) as *const AnyObject;
        let properties = NSDictionary::<NSBitmapImageRepPropertyKey, AnyObject>::from_slices(
            &[objc2_app_kit::NSImageCompressionFactor],
            &[&*quality_object],
        );
        let Some(data) =
            rep.representationUsingType_properties(NSBitmapImageFileType::JPEG, &properties)
        else {
            return Err("snapshot JPEG encode failed".to_string());
        };
        Ok(data.to_vec())
    }
}

#[cfg(any(
    target_os = "linux",
    target_os = "freebsd",
    target_os = "dragonfly",
    target_os = "openbsd",
    target_os = "netbsd"
))]
pub mod active {
    use std::sync::mpsc::Sender;
    use std::sync::{Arc, Mutex};

    use gtk::cairo;
    use gtk::prelude::*;
    use webkit2gtk::{SnapshotOptions, SnapshotRegion, WebViewExt};
    use wry::WebViewExtUnix;

    use super::base64_encode;

    /// The snapshot outcome, exactly once per capture.
    pub type CaptureSlot = Arc<Mutex<Option<Result<String, String>>>>;

    pub fn begin_webview_jpeg(webview: &wry::WebView, slot: CaptureSlot, done: Sender<()>) {
        webview.webview().snapshot(
            SnapshotRegion::Visible,
            SnapshotOptions::NONE,
            None::<&gtk::gio::Cancellable>,
            move |result| {
                let outcome = result
                    .map_err(|error| error.to_string())
                    .and_then(|surface| encode_jpeg(surface))
                    .map(|bytes| base64_encode(&bytes));
                *slot.lock().expect("capture slot poisoned") = Some(outcome);
                let _ = done.send(());
            },
        );
    }

    fn encode_jpeg(surface: cairo::Surface) -> Result<Vec<u8>, String> {
        let image = cairo::ImageSurface::try_from(surface)
            .map_err(|_| "the snapshot is not an image".to_string())?;
        let pixbuf = gdk::pixbuf_get_from_surface(&image, 0, 0, image.width(), image.height())
            .ok_or_else(|| "snapshot conversion failed".to_string())?;
        pixbuf
            .save_to_bufferv("jpeg", &[("quality", "70")])
            .map_err(|error| error.to_string())
    }
}

#[cfg(target_os = "windows")]
pub mod active {
    use std::sync::mpsc::Sender;
    use std::sync::{Arc, Mutex};

    use webview2_com::CapturePreviewCompletedHandler;
    use webview2_com::Microsoft::Web::WebView2::Win32::COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_JPEG;
    use windows::Win32::System::Com::{IStream, STREAM_SEEK_SET};
    use windows::Win32::UI::Shell::SHCreateMemStream;
    use wry::WebViewExtWindows;

    use super::base64_encode;

    /// The snapshot outcome, exactly once per capture.
    pub type CaptureSlot = Arc<Mutex<Option<Result<String, String>>>>;

    pub fn begin_webview_jpeg(webview: &wry::WebView, slot: CaptureSlot, done: Sender<()>) {
        if let Err(message) = request(webview, Arc::clone(&slot), done.clone()) {
            *slot.lock().expect("capture slot poisoned") = Some(Err(message));
            let _ = done.send(());
        }
    }

    fn request(webview: &wry::WebView, slot: CaptureSlot, done: Sender<()>) -> Result<(), String> {
        let stream = unsafe { SHCreateMemStream(None) }
            .ok_or_else(|| "cannot create a memory stream".to_string())?;
        let filled = stream.clone();
        let handler = CapturePreviewCompletedHandler::create(Box::new(move |result| {
            let outcome = result
                .map_err(|error| error.to_string())
                .and_then(|()| read_all(&filled))
                .map(|bytes| base64_encode(&bytes));
            *slot.lock().expect("capture slot poisoned") = Some(outcome);
            let _ = done.send(());
            Ok(())
        }));
        unsafe {
            webview
                .controller()
                .CoreWebView2()
                .and_then(|core| {
                    core.CapturePreview(
                        COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_JPEG,
                        &stream,
                        &handler,
                    )
                })
                .map_err(|error| error.to_string())
        }
    }

    fn read_all(stream: &IStream) -> Result<Vec<u8>, String> {
        unsafe { stream.Seek(0, STREAM_SEEK_SET, None) }.map_err(|error| error.to_string())?;
        let mut bytes = Vec::new();
        let mut chunk = [0u8; 65536];
        loop {
            let mut read = 0u32;
            let status = unsafe {
                stream.Read(
                    chunk.as_mut_ptr().cast(),
                    chunk.len() as u32,
                    Some(&mut read),
                )
            };
            status.ok().map_err(|error| error.to_string())?;
            if read == 0 {
                return Ok(bytes);
            }
            bytes.extend_from_slice(&chunk[..read as usize]);
        }
    }
}

pub use active::{begin_webview_jpeg, CaptureSlot};

/// Standard base64 (RFC 4648, padded) so the crate needs no new dependency.
fn base64_encode(bytes: &[u8]) -> String {
    const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut encoded = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let bytes = [
            chunk[0],
            *chunk.get(1).unwrap_or(&0),
            *chunk.get(2).unwrap_or(&0),
        ];
        let word = (u32::from(bytes[0]) << 16) | (u32::from(bytes[1]) << 8) | u32::from(bytes[2]);
        encoded.push(ALPHABET[(word >> 18) as usize & 63] as char);
        encoded.push(ALPHABET[(word >> 12) as usize & 63] as char);
        encoded.push(if chunk.len() > 1 {
            ALPHABET[(word >> 6) as usize & 63] as char
        } else {
            '='
        });
        encoded.push(if chunk.len() > 2 {
            ALPHABET[word as usize & 63] as char
        } else {
            '='
        });
    }
    encoded
}

#[cfg(test)]
mod tests {
    use super::base64_encode;

    #[test]
    fn base64_matches_known_vectors() {
        assert_eq!(base64_encode(b""), "");
        assert_eq!(base64_encode(b"f"), "Zg==");
        assert_eq!(base64_encode(b"fo"), "Zm8=");
        assert_eq!(base64_encode(b"foo"), "Zm9v");
        assert_eq!(base64_encode(b"foobar"), "Zm9vYmFy");
    }
}
