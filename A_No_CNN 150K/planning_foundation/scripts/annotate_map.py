import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


ROOT = Path(__file__).resolve().parents[2]


PRESET_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "Building Footprint": {
        "feature_type": "building_footprint",
        "geometry_mode": "polygon",
        "labels": ["candidate"],
        "properties": {
            "verification_status": "needs_human_review",
        },
        "feature_id_hint": "building_",
    },
    "Launch Point": {
        "feature_type": "launch_point",
        "geometry_mode": "point",
        "labels": ["candidate"],
        "properties": {
            "verification_status": "needs_human_review",
        },
        "feature_id_hint": "launch_point_",
    },
    "Landing Point": {
        "feature_type": "landing_point",
        "geometry_mode": "point",
        "labels": ["candidate"],
        "properties": {
            "verification_status": "needs_human_review",
        },
        "feature_id_hint": "landing_point_",
    },
    "Emergency Landing": {
        "feature_type": "emergency_landing_point",
        "geometry_mode": "point",
        "labels": ["candidate", "backup"],
        "properties": {
            "verification_status": "needs_human_review",
        },
        "feature_id_hint": "emergency_landing_",
    },
    "No-Fly Zone": {
        "feature_type": "no_fly_zone",
        "geometry_mode": "polygon",
        "labels": ["candidate"],
        "properties": {
            "risk_level": "high",
            "verification_status": "needs_human_review",
        },
        "feature_id_hint": "no_fly_zone_",
    },
    "Flight Corridor": {
        "feature_type": "flight_corridor",
        "geometry_mode": "polygon",
        "labels": ["candidate"],
        "properties": {
            "verification_status": "needs_human_review",
        },
        "feature_id_hint": "flight_corridor_",
    },
    "Slow Zone": {
        "feature_type": "slow_zone",
        "geometry_mode": "polygon",
        "labels": ["candidate"],
        "properties": {
            "verification_status": "needs_human_review",
        },
        "feature_id_hint": "slow_zone_",
    },
    "Staging Area": {
        "feature_type": "staging_area",
        "geometry_mode": "polygon",
        "labels": ["candidate"],
        "properties": {
            "verification_status": "needs_human_review",
        },
        "feature_id_hint": "staging_area_",
    },
}


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _load_matplotlib(interactive: bool):
    try:
        import matplotlib

        if not interactive:
            matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.widgets import Button, RadioButtons, TextBox
    except ImportError as exc:
        print(f"[ERROR] Missing required dependencies: {exc}")
        print("Please install matplotlib.")
        raise SystemExit(1) from exc
    return plt, Button, RadioButtons, TextBox


def _json_text(value: Dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False)


def _split_csv(text: str) -> List[str]:
    items: List[str] = []
    for part in str(text).split(","):
        trimmed = part.strip()
        if trimmed:
            items.append(trimmed)
    return items


def _parse_properties(text: str) -> Dict[str, Any]:
    raw = str(text).strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"properties_json must be valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("properties_json must decode to an object")
    return parsed


def _bounds_from_manifest(manifest: Dict[str, Any]) -> Dict[str, float]:
    bounds = manifest["bounds_world_xy_m"]
    return {
        "x_min": float(bounds["x_min"]),
        "x_max": float(bounds["x_max"]),
        "y_min": float(bounds["y_min"]),
        "y_max": float(bounds["y_max"]),
    }


def _point_in_bounds(x: float, y: float, bounds: Dict[str, float]) -> bool:
    return (
        bounds["x_min"] <= float(x) <= bounds["x_max"]
        and bounds["y_min"] <= float(y) <= bounds["y_max"]
    )


def _annotation_doc(path: Path) -> Dict[str, Any]:
    if path.exists():
        return _load_json(path)
    return {
        "schema_name": "site_annotations",
        "schema_version": "1.0.0",
        "map_id": "city_environ",
        "features": [],
    }


def _select_occupancy_layer(
    manifest: Dict[str, Any],
    altitude_m: float,
    layer_id: Optional[str],
) -> Dict[str, Any]:
    layers = manifest.get("occupancy_layers", [])
    if layer_id:
        for layer in layers:
            if str(layer.get("layer_id")) == str(layer_id):
                return layer
        raise ValueError(f"occupancy layer not found: {layer_id}")

    exact = [layer for layer in layers if abs(float(layer.get("altitude_m", -9999.0)) - float(altitude_m)) <= 1e-6]
    if not exact:
        raise ValueError(f"no occupancy layer found for altitude {altitude_m}")

    recommended = [layer for layer in exact if bool(layer.get("recommended_for_altitude", False))]
    if recommended:
        candidates = recommended
    else:
        candidates = exact

    def _area(layer: Dict[str, Any]) -> float:
        bounds = layer["bounds_world_xy_m"]
        width = float(bounds["x_max"]) - float(bounds["x_min"])
        height = float(bounds["y_max"]) - float(bounds["y_min"])
        return width * height

    return max(candidates, key=_area)


def _select_raster_layer(
    manifest: Dict[str, Any],
    occupancy_layer: Dict[str, Any],
    use_debug_raster: bool,
    raster_style: str,
) -> Tuple[Path, Dict[str, Any]]:
    if raster_style == "height_composite":
        for raster in manifest.get("raster_layers", []):
            if str(raster.get("kind")) != "height_obstacle_composite":
                continue
            raster_path = (ROOT / str(raster["path"])).resolve()
            if not raster_path.exists():
                raise FileNotFoundError(f"height composite raster not found: {raster_path}")
            return raster_path, raster
        raise ValueError("height composite raster not found in manifest; build it first")

    source_id = str(occupancy_layer["layer_id"])
    for raster in manifest.get("raster_layers", []):
        if str(raster.get("source_layer_id")) != source_id:
            continue
        key = "debug_path" if use_debug_raster and raster.get("debug_path") else "path"
        raster_path = (ROOT / str(raster[key])).resolve()
        if not raster_path.exists():
            raise FileNotFoundError(f"raster file not found: {raster_path}")
        return raster_path, raster
    raise ValueError(f"no raster layer found for occupancy layer {source_id}")


class AnnotationEditor:
    def __init__(
        self,
        manifest: Dict[str, Any],
        target_annotation_path: Path,
        occupancy_layer: Dict[str, Any],
        raster_path: Path,
        raster_info: Dict[str, Any],
        raster_style: str,
        interactive: bool,
        snapshot_output: Optional[Path],
        initial_feature_id: str,
        initial_feature_type: str,
        initial_geometry_mode: str,
        initial_labels: str,
        initial_properties_json: str,
        show_feature_labels: bool,
    ) -> None:
        self.manifest = manifest
        self.target_annotation_path = target_annotation_path
        self.occupancy_layer = occupancy_layer
        self.raster_path = raster_path
        self.raster_info = raster_info
        self.raster_style = raster_style
        self.interactive = interactive
        self.snapshot_output = snapshot_output
        self.feature_id = initial_feature_id
        self.feature_type = initial_feature_type
        self.geometry_mode = initial_geometry_mode
        self.labels_text = initial_labels
        self.properties_json_text = initial_properties_json
        self.show_feature_labels = show_feature_labels
        self.active_preset_name = "Custom"

        self.bounds = _bounds_from_manifest(manifest)
        self.overlay_paths = self._resolve_overlay_paths()
        self.overlay_docs = self._load_overlay_docs()

        self.draft_points: List[Tuple[float, float]] = []
        self.fig = None
        self.ax = None
        self.status_text = None
        self.Button = None
        self.RadioButtons = None
        self.TextBox = None
        self.plt = None

        self._artists: List[Any] = []
        self._draft_artists: List[Any] = []
        self._last_message = "Ready."

    def _resolve_overlay_paths(self) -> List[Path]:
        seen: List[Path] = []
        for item in self.manifest.get("site_annotation_paths", []):
            path = (ROOT / str(item)).resolve()
            if path not in seen:
                seen.append(path)
        if self.target_annotation_path not in seen:
            seen.append(self.target_annotation_path)
        return seen

    def _load_overlay_docs(self) -> List[Tuple[Path, Dict[str, Any]]]:
        docs: List[Tuple[Path, Dict[str, Any]]] = []
        for path in self.overlay_paths:
            docs.append((path, _annotation_doc(path)))
        return docs

    def _feature_color(self, feature: Dict[str, Any], source_path: Path) -> str:
        feature_type = str(feature.get("feature_type", ""))
        if source_path == self.target_annotation_path:
            if "no_fly" in feature_type:
                return "#d62728"
            if "building" in feature_type:
                return "#ff7f0e"
            if "launch" in feature_type or "landing" in feature_type:
                return "#2ca02c"
            return "#17becf"
        return "#7f7f7f"

    def _setup_matplotlib(self) -> None:
        self.plt, self.Button, self.RadioButtons, self.TextBox = _load_matplotlib(self.interactive)

    def setup_plot(self) -> None:
        self._setup_matplotlib()
        self.fig = self.plt.figure(figsize=(15, 10))
        self.ax = self.fig.add_axes([0.05, 0.08, 0.68, 0.86])

        image = self.plt.imread(str(self.raster_path))
        extent_bounds = self.occupancy_layer["bounds_world_xy_m"]
        if self.raster_style == "height_composite" and isinstance(self.raster_info.get("bounds_world_xy_m"), dict):
            extent_bounds = self.raster_info["bounds_world_xy_m"]
        extent = [
            float(extent_bounds["x_min"]),
            float(extent_bounds["x_max"]),
            float(extent_bounds["y_min"]),
            float(extent_bounds["y_max"]),
        ]
        self.ax.imshow(image, origin="lower", extent=extent, interpolation="nearest")
        self.ax.set_aspect("equal", adjustable="box")
        self.ax.set_xlabel("X (meters)")
        self.ax.set_ylabel("Y (meters)")
        title_suffix = "Composite height raster" if self.raster_style == "height_composite" else f"Single slice raster @ {self.occupancy_layer['altitude_m']}m"
        self.ax.set_title(
            "City Annotation Editor\n"
            f"{title_suffix}. Left click to add point/vertex, right click to undo. "
            "Use buttons or keys 1/2, Enter, Esc, Backspace."
        )
        self.ax.grid(True, alpha=0.2)
        self.status_text = self.ax.text(
            0.02,
            0.98,
            "",
            transform=self.ax.transAxes,
            verticalalignment="top",
            bbox=dict(boxstyle="round", facecolor="white", alpha=0.85),
            fontsize=9,
        )

        self._build_widgets()
        self.fig.canvas.mpl_connect("button_press_event", self.on_click)
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)
        self.redraw()

    def _add_raster_legend(self) -> None:
        if self.raster_style != "height_composite":
            return
        try:
            from matplotlib.patches import Patch
        except Exception:
            return
        handles = [
            Patch(facecolor="#4daf4a", edgecolor="black", label="top 40-60m"),
            Patch(facecolor="#ffd92f", edgecolor="black", label="top 60-80m"),
            Patch(facecolor="#ff7f00", edgecolor="black", label="top 80-100m"),
            Patch(facecolor="#e41a1c", edgecolor="black", label="top >=100m"),
        ]
        legend = self.ax.legend(handles=handles, loc="lower left", framealpha=0.9, fontsize=8, title="Obstacle height")
        self._artists.append(legend)

    def _build_widgets(self) -> None:
        feature_id_ax = self.fig.add_axes([0.76, 0.88, 0.20, 0.05])
        feature_type_ax = self.fig.add_axes([0.76, 0.80, 0.20, 0.05])
        labels_ax = self.fig.add_axes([0.76, 0.72, 0.20, 0.05])
        properties_ax = self.fig.add_axes([0.76, 0.60, 0.20, 0.08])
        mode_ax = self.fig.add_axes([0.76, 0.45, 0.20, 0.12])

        self.feature_id_box = self.TextBox(feature_id_ax, "feature_id", initial=self.feature_id)
        self.feature_type_box = self.TextBox(feature_type_ax, "feature_type", initial=self.feature_type)
        self.labels_box = self.TextBox(labels_ax, "labels", initial=self.labels_text)
        self.properties_box = self.TextBox(properties_ax, "properties_json", initial=self.properties_json_text)
        self.mode_radio = self.RadioButtons(mode_ax, ("point", "polygon"), active=0 if self.geometry_mode == "point" else 1)

        self.feature_id_box.on_submit(self._set_feature_id)
        self.feature_type_box.on_submit(self._set_feature_type)
        self.labels_box.on_submit(self._set_labels)
        self.properties_box.on_submit(self._set_properties)
        self.mode_radio.on_clicked(self._set_geometry_mode)

        buttons = [
            ("Preset...", [0.76, 0.38, 0.20, 0.05], self.open_preset_dialog),
            ("Save Feature", [0.76, 0.31, 0.20, 0.05], self.save_feature),
            ("Undo Vertex", [0.76, 0.24, 0.20, 0.05], self.undo_last_vertex),
            ("Clear Draft", [0.76, 0.17, 0.20, 0.05], self.clear_draft),
            ("Save Snapshot", [0.76, 0.10, 0.20, 0.05], self.save_snapshot),
            ("Quit", [0.76, 0.03, 0.20, 0.05], self.quit),
        ]
        self._buttons = []
        for label, rect, callback in buttons:
            ax = self.fig.add_axes(rect)
            btn = self.Button(ax, label)
            btn.on_clicked(callback)
            self._buttons.append(btn)

    def _set_feature_id(self, value: str) -> None:
        self.feature_id = value.strip()
        self.redraw()

    def _set_feature_type(self, value: str) -> None:
        self.feature_type = value.strip()
        self.redraw()

    def _set_labels(self, value: str) -> None:
        self.labels_text = value
        self.redraw()

    def _set_properties(self, value: str) -> None:
        self.properties_json_text = value
        self.redraw()

    def _set_geometry_mode(self, value: str) -> None:
        self.geometry_mode = str(value)
        if self.geometry_mode == "point" and len(self.draft_points) > 1:
            self.draft_points = [self.draft_points[-1]]
        self.redraw()

    def _sync_text_widgets(self) -> None:
        self.feature_id_box.set_val(self.feature_id)
        self.feature_type_box.set_val(self.feature_type)
        self.labels_box.set_val(self.labels_text)
        self.properties_box.set_val(self.properties_json_text)
        self.mode_radio.set_active(0 if self.geometry_mode == "point" else 1)

    def _apply_preset(self, preset_name: str) -> None:
        if preset_name not in PRESET_TEMPLATES:
            raise ValueError(f"unknown preset: {preset_name}")
        preset = PRESET_TEMPLATES[preset_name]
        self.active_preset_name = preset_name
        self.feature_type = str(preset["feature_type"])
        self.geometry_mode = str(preset["geometry_mode"])
        self.labels_text = ",".join(preset.get("labels", []))
        properties = dict(preset.get("properties", {}))
        if self.feature_type in {"launch_point", "landing_point", "handoff_point", "emergency_landing_point", "flight_corridor", "slow_zone", "staging_area"}:
            properties.setdefault("preferred_altitude_m", float(self.occupancy_layer.get("altitude_m", 80.0)))
        self.properties_json_text = _json_text(properties)
        if not self.feature_id.strip():
            self.feature_id = str(preset.get("feature_id_hint", "feature_"))
        if self.geometry_mode == "point" and len(self.draft_points) > 1:
            self.draft_points = [self.draft_points[-1]]
        self._sync_text_widgets()
        self._last_message = f"Applied preset: {preset_name}"
        self.redraw()

    def open_preset_dialog(self, event=None) -> None:
        try:
            import tkinter as tk
            from tkinter import ttk
        except Exception as exc:
            self._last_message = f"Preset dialog unavailable: {exc}"
            self.redraw()
            return

        root = tk.Tk()
        root.title("Annotation Preset")
        root.resizable(False, False)
        root.attributes("-topmost", True)

        selected_name = tk.StringVar(value=self.active_preset_name if self.active_preset_name in PRESET_TEMPLATES else list(PRESET_TEMPLATES.keys())[0])
        description_var = tk.StringVar()

        ttk.Label(root, text="Select preset template").grid(row=0, column=0, padx=12, pady=(12, 6), sticky="w")
        combo = ttk.Combobox(root, textvariable=selected_name, values=list(PRESET_TEMPLATES.keys()), state="readonly", width=28)
        combo.grid(row=1, column=0, padx=12, pady=4, sticky="we")

        def _refresh_description(*_args: Any) -> None:
            preset = PRESET_TEMPLATES[selected_name.get()]
            desc = (
                f"type={preset['feature_type']}, mode={preset['geometry_mode']}, "
                f"labels={','.join(preset.get('labels', [])) or '-'}"
            )
            description_var.set(desc)

        ttk.Label(root, textvariable=description_var, wraplength=260).grid(row=2, column=0, padx=12, pady=(6, 10), sticky="w")
        _refresh_description()
        combo.bind("<<ComboboxSelected>>", _refresh_description)

        def _apply() -> None:
            self._apply_preset(selected_name.get())
            root.destroy()

        def _cancel() -> None:
            root.destroy()

        buttons = ttk.Frame(root)
        buttons.grid(row=3, column=0, padx=12, pady=(0, 12), sticky="e")
        ttk.Button(buttons, text="Apply", command=_apply).grid(row=0, column=0, padx=(0, 8))
        ttk.Button(buttons, text="Cancel", command=_cancel).grid(row=0, column=1)
        root.mainloop()

    def _iter_features(self) -> Sequence[Tuple[Path, Dict[str, Any]]]:
        items: List[Tuple[Path, Dict[str, Any]]] = []
        for path, doc in self.overlay_docs:
            for feature in doc.get("features", []):
                items.append((path, feature))
        return items

    def redraw(self) -> None:
        if self.ax is None or self.fig is None:
            return
        for artist in self._artists:
            try:
                artist.remove()
            except Exception:
                pass
        self._artists = []
        for artist in self._draft_artists:
            try:
                artist.remove()
            except Exception:
                pass
        self._draft_artists = []

        for source_path, feature in self._iter_features():
            self._draw_feature(source_path, feature)
        self._draw_draft()
        self._add_raster_legend()
        self._update_status()
        self.fig.canvas.draw_idle()

    def _draw_feature(self, source_path: Path, feature: Dict[str, Any]) -> None:
        geometry = feature.get("geometry", {})
        color = self._feature_color(feature, source_path)
        source_is_target = source_path == self.target_annotation_path
        linewidth = 2.0 if source_is_target else 1.0
        alpha = 0.85 if source_is_target else 0.45

        if geometry.get("type") == "Point":
            x, y = geometry["coordinates_world_xy_m"]
            artist = self.ax.scatter([x], [y], c=color, s=90, marker="o", edgecolors="black", linewidths=0.8, alpha=alpha)
            self._artists.append(artist)
            if self.show_feature_labels:
                text = self.ax.text(x + 2.0, y + 2.0, str(feature.get("feature_id", "")), color=color, fontsize=8, alpha=alpha)
                self._artists.append(text)
        elif geometry.get("type") == "Polygon":
            ring = geometry["ring_world_xy_m"]
            xs = [float(point[0]) for point in ring] + [float(ring[0][0])]
            ys = [float(point[1]) for point in ring] + [float(ring[0][1])]
            line = self.ax.plot(xs, ys, color=color, linewidth=linewidth, alpha=alpha)[0]
            fill = self.ax.fill(xs, ys, color=color, alpha=0.08 if source_is_target else 0.03)[0]
            self._artists.extend([line, fill])
            if self.show_feature_labels:
                cx = sum(xs[:-1]) / len(ring)
                cy = sum(ys[:-1]) / len(ring)
                text = self.ax.text(cx, cy, str(feature.get("feature_id", "")), color=color, fontsize=8, alpha=alpha)
                self._artists.append(text)

    def _draw_draft(self) -> None:
        if not self.draft_points:
            return
        xs = [point[0] for point in self.draft_points]
        ys = [point[1] for point in self.draft_points]
        scatter = self.ax.scatter(xs, ys, c="#00ffff", s=80, marker="x", linewidths=2.0, zorder=6)
        self._draft_artists.append(scatter)
        if self.geometry_mode == "polygon" and len(self.draft_points) >= 2:
            line = self.ax.plot(xs, ys, color="#00ffff", linewidth=2.0, linestyle="--", zorder=6)[0]
            self._draft_artists.append(line)

    def _update_status(self) -> None:
        if self.status_text is None:
            return
        lines = [
            f"target_file: {self.target_annotation_path.name}",
            f"layer: {self.occupancy_layer['layer_id']} @ {self.occupancy_layer['altitude_m']}m",
            f"raster: {self.raster_style}",
            f"preset: {self.active_preset_name}",
            f"mode: {self.geometry_mode}",
            f"feature_id: {self.feature_id or '<empty>'}",
            f"feature_type: {self.feature_type or '<empty>'}",
            f"draft_points: {len(self.draft_points)}",
            self._last_message,
        ]
        self.status_text.set_text("\n".join(lines))

    def on_click(self, event) -> None:
        if self.ax is None or event.inaxes != self.ax:
            return
        if event.xdata is None or event.ydata is None:
            return
        x = float(event.xdata)
        y = float(event.ydata)
        if not _point_in_bounds(x, y, self.bounds):
            self._last_message = f"Out of bounds click ignored: ({x:.1f}, {y:.1f})"
            self.redraw()
            return

        if event.button == 1:
            if self.geometry_mode == "point":
                self.draft_points = [(x, y)]
            else:
                self.draft_points.append((x, y))
            self._last_message = f"Added point: ({x:.1f}, {y:.1f})"
        elif event.button == 3:
            self.undo_last_vertex()
            return
        self.redraw()

    def on_key(self, event) -> None:
        key = str(event.key)
        if key == "1":
            self._set_geometry_mode("point")
        elif key == "2":
            self._set_geometry_mode("polygon")
        elif key == "enter":
            self.save_feature()
        elif key == "p":
            self.open_preset_dialog()
        elif key == "escape":
            self.clear_draft()
        elif key == "backspace":
            self.undo_last_vertex()

    def undo_last_vertex(self, event=None) -> None:
        if self.draft_points:
            self.draft_points.pop()
            self._last_message = "Removed last draft vertex."
        else:
            self._last_message = "Draft is already empty."
        self.redraw()

    def clear_draft(self, event=None) -> None:
        self.draft_points = []
        self._last_message = "Draft cleared."
        self.redraw()

    def _current_feature(self) -> Dict[str, Any]:
        if not self.feature_id:
            raise ValueError("feature_id is required")
        if not self.feature_type:
            raise ValueError("feature_type is required")
        if self.geometry_mode == "point":
            if len(self.draft_points) != 1:
                raise ValueError("point mode requires exactly one draft point")
            geometry = {
                "type": "Point",
                "coordinates_world_xy_m": [self.draft_points[0][0], self.draft_points[0][1]],
            }
        else:
            if len(self.draft_points) < 3:
                raise ValueError("polygon mode requires at least three draft points")
            geometry = {
                "type": "Polygon",
                "ring_world_xy_m": [[x, y] for x, y in self.draft_points],
            }
        return {
            "feature_id": self.feature_id,
            "feature_type": self.feature_type,
            "geometry": geometry,
            "labels": _split_csv(self.labels_text),
            "properties": _parse_properties(self.properties_json_text),
        }

    def save_feature(self, event=None) -> None:
        try:
            feature = self._current_feature()
            doc = _annotation_doc(self.target_annotation_path)
            existing = [item for item in doc.get("features", []) if item.get("feature_id") != self.feature_id]
            existing.append(feature)
            doc["features"] = existing
            self.target_annotation_path.parent.mkdir(parents=True, exist_ok=True)
            self.target_annotation_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
            self.overlay_docs = self._load_overlay_docs()
            self._last_message = f"Saved feature '{self.feature_id}' to {self.target_annotation_path.name}"
            self.draft_points = []
        except Exception as exc:
            self._last_message = f"Save failed: {exc}"
        self.redraw()

    def save_snapshot(self, event=None) -> None:
        if self.fig is None:
            return
        if self.snapshot_output is None:
            self.snapshot_output = ROOT / "logs" / "annotation_snapshot.png"
        out_path = self.snapshot_output if self.snapshot_output.is_absolute() else (ROOT / self.snapshot_output).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        self.fig.savefig(str(out_path), dpi=150, bbox_inches="tight")
        self._last_message = f"Snapshot saved: {out_path.name}"
        self.redraw()

    def quit(self, event=None) -> None:
        if self.plt is not None:
            self.plt.close(self.fig)

    def run(self) -> int:
        self.setup_plot()
        if self.interactive:
            self.plt.show()
        else:
            self.save_snapshot()
            self.plt.close(self.fig)
        return 0


def _list_layers(manifest: Dict[str, Any]) -> None:
    print("Available occupancy layers:")
    for layer in manifest.get("occupancy_layers", []):
        print(
            f"  {layer['layer_id']}: altitude={layer['altitude_m']}m "
            f"recommended={layer['recommended_for_altitude']} usable={layer['usable_for_planning']}"
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Interactive map annotation tool for planning_foundation.")
    parser.add_argument(
        "--manifest",
        default="planning_foundation/data/manifests/city_environ_layers.json",
        help="path to map manifest",
    )
    parser.add_argument(
        "--annotation-file",
        default="planning_foundation/data/annotations/city_environ_semantics.seed.json",
        help="target annotation json file",
    )
    parser.add_argument("--altitude", type=float, default=80.0, help="altitude layer to display")
    parser.add_argument("--layer-id", default=None, help="explicit occupancy layer id override")
    parser.add_argument("--feature-id", default="", help="initial feature id")
    parser.add_argument("--feature-type", default="building_footprint", help="initial feature type")
    parser.add_argument("--geometry-mode", choices=["point", "polygon"], default="polygon")
    parser.add_argument("--labels", default="", help="comma-separated initial labels")
    parser.add_argument("--properties-json", default="{}", help="initial properties JSON object")
    parser.add_argument(
        "--raster-style",
        choices=["height_composite", "single"],
        default="height_composite",
        help="background raster style for annotation",
    )
    parser.add_argument("--use-debug-raster", action="store_true", help="show tri-state debug raster if available")
    parser.add_argument("--hide-feature-labels", action="store_true", help="hide feature id text overlays")
    parser.add_argument("--list-layers", action="store_true", help="list available layers and exit")
    parser.add_argument("--interactive", dest="interactive", action="store_true", default=True)
    parser.add_argument("--no-interactive", dest="interactive", action="store_false")
    parser.add_argument(
        "--snapshot-output",
        default="logs/annotation_editor_smoke.png",
        help="snapshot output for non-interactive mode",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    manifest_path = (ROOT / args.manifest).resolve()
    target_annotation_path = (ROOT / args.annotation_file).resolve()
    manifest = _load_json(manifest_path)

    if args.list_layers:
        _list_layers(manifest)
        return 0

    occupancy_layer = _select_occupancy_layer(manifest, args.altitude, args.layer_id)
    raster_path, raster_info = _select_raster_layer(
        manifest,
        occupancy_layer,
        args.use_debug_raster,
        str(args.raster_style),
    )

    editor = AnnotationEditor(
        manifest=manifest,
        target_annotation_path=target_annotation_path,
        occupancy_layer=occupancy_layer,
        raster_path=raster_path,
        raster_info=raster_info,
        raster_style=str(args.raster_style),
        interactive=bool(args.interactive),
        snapshot_output=(ROOT / args.snapshot_output).resolve() if args.snapshot_output else None,
        initial_feature_id=str(args.feature_id),
        initial_feature_type=str(args.feature_type),
        initial_geometry_mode=str(args.geometry_mode),
        initial_labels=str(args.labels),
        initial_properties_json=str(args.properties_json),
        show_feature_labels=not bool(args.hide_feature_labels),
    )
    return editor.run()


if __name__ == "__main__":
    raise SystemExit(main())
