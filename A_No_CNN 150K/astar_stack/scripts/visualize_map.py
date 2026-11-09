"""
Map visualization tool for AirSim A* planning.
Allows interactive selection of start and goal points on the occupancy grid.

Usage:
    python visualize_map.py --grid-path astar_stack/maps/generated/city_depthscan_full_z80_res4.npz
    python visualize_map.py --grid-path astar_stack/maps/generated/city_depthscan_full_z80_res4.npz --start-x 0 --start-y 0 --goal-x 200 --goal-y 200
    python visualize_map.py --grid-path astar_stack/maps/generated/city_depthscan_full_z80_res4.npz --interactive
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Tuple

try:
    import matplotlib.pyplot as plt
    from matplotlib.widgets import Button
except ImportError as e:
    print(f"[ERROR] Missing required dependencies: {e}")
    print("Please install: pip install matplotlib numpy")
    sys.exit(1)

# Add project root to path
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from astar_stack.core.grid_map import GridMap


class MapVisualizer:
    """Interactive map visualization with start/goal selection."""
    
    def __init__(self, grid_map: GridMap, interactive: bool = True, output_path: Optional[Path] = None):
        self.grid_map = grid_map
        self.interactive = interactive
        self.output_path = Path(output_path) if output_path is not None else Path("selected_points.json")
        self.start_point: Optional[Tuple[float, float]] = None
        self.goal_point: Optional[Tuple[float, float]] = None
        self.fig = None
        self.ax = None
        self.scatter_start = None
        self.scatter_goal = None
        self.status_text = None
        
    def load_grid(self, grid_path: str) -> None:
        """Load occupancy grid from file."""
        self.grid_map = GridMap.load_npz(grid_path)
        print(f"[INFO] Loaded grid: {grid_path}")
        print(f"[INFO] Grid shape: {self.grid_map.occupancy.shape}")
        print(f"[INFO] Resolution: {self.grid_map.resolution}m")
        print(f"[INFO] Bounds: x=[{self.grid_map.origin_x}, {self.grid_map.x_max}], y=[{self.grid_map.origin_y}, {self.grid_map.y_max}]")
        print(f"[INFO] Occupancy ratio: {self.grid_map.occupancy.mean():.4f}")
        
    def world_to_grid(self, x: float, y: float) -> Tuple[int, int]:
        """Convert world coordinates to grid indices."""
        gy, gx = self.grid_map.world_to_grid(x, y)
        return gx, gy
        
    def grid_to_world(self, gx: int, gy: int) -> Tuple[float, float]:
        """Convert grid indices to world coordinates."""
        return self.grid_map.grid_to_world(gy, gx)
        
    def is_free(self, x: float, y: float) -> bool:
        """Check if a world position is free."""
        return self.grid_map.is_free_world(x, y)
        
    def setup_plot(self) -> None:
        """Initialize matplotlib plot."""
        self.fig, self.ax = plt.subplots(figsize=(14, 12))
        
        # Display occupancy grid
        extent = [
            self.grid_map.origin_x,
            self.grid_map.x_max,
            self.grid_map.origin_y,
            self.grid_map.y_max,
        ]
        
        self.ax.imshow(
            self.grid_map.occupancy,
            origin='lower',
            extent=extent,
            cmap='RdYlGn_r',
            vmin=0,
            vmax=1,
            alpha=0.7,
            interpolation='nearest',
        )
        
        self.ax.set_xlabel('X (meters)')
        self.ax.set_ylabel('Y (meters)')
        self.ax.set_title('AirSim A* Planning - Map Visualization\nClick to set START (green) and GOAL (red) points')
        self.ax.grid(True, alpha=0.3)
        
        # Add colorbar
        cbar = plt.colorbar(self.ax.images[0], ax=self.ax)
        cbar.set_label('Occupancy (0=Free, 1=Occupied)')
        
        # Status text
        self.status_text = self.ax.text(
            0.02, 0.98, '',
            transform=self.ax.transAxes,
            verticalalignment='top',
            bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8),
            fontsize=10
        )
        
        if self.interactive:
            self.fig.canvas.mpl_connect('button_press_event', self.on_click)
            self.add_buttons()
            
        self.update_status()
        
    def add_buttons(self) -> None:
        """Add control buttons to the plot."""
        ax_clear = plt.axes([0.15, 0.02, 0.1, 0.04])
        ax_save = plt.axes([0.30, 0.02, 0.1, 0.04])
        ax_print = plt.axes([0.45, 0.02, 0.1, 0.04])
        ax_quit = plt.axes([0.60, 0.02, 0.1, 0.04])
        
        btn_clear = Button(ax_clear, 'Clear')
        btn_save = Button(ax_save, 'Save')
        btn_print = Button(ax_print, 'Print')
        btn_quit = Button(ax_quit, 'Quit')
        
        btn_clear.on_clicked(self.clear_points)
        btn_save.on_clicked(self.save_points)
        btn_print.on_clicked(self.print_points)
        btn_quit.on_clicked(self.quit)
        
    def on_click(self, event) -> None:
        """Handle mouse click events."""
        if event.inaxes != self.ax:
            return
            
        x, y = event.xdata, event.ydata
        
        if x is None or y is None:
            return
            
        # Check if point is within bounds
        if not (self.grid_map.origin_x <= x <= self.grid_map.x_max and
                self.grid_map.origin_y <= y <= self.grid_map.y_max):
            print(f"[WARN] Click outside map bounds: ({x:.1f}, {y:.1f})")
            return
            
        # Check if point is free
        if not self.is_free(x, y):
            print(f"[WARN] Selected occupied position: ({x:.1f}, {y:.1f})")
            # Allow it but warn
            
        # Set start point on left click, goal on right click
        if event.button == 1:  # Left click
            self.start_point = (x, y)
            print(f"[INFO] Start set: ({x:.1f}, {y:.1f})")
        elif event.button == 3:  # Right click
            self.goal_point = (x, y)
            print(f"[INFO] Goal set: ({x:.1f}, {y:.1f})")
            
        self.update_plot()
        self.update_status()
        
    def update_plot(self) -> None:
        """Update the plot with current points."""
        # Remove old scatter plots
        if self.scatter_start:
            self.scatter_start.remove()
        if self.scatter_goal:
            self.scatter_goal.remove()
            
        # Plot start point
        if self.start_point:
            self.scatter_start = self.ax.scatter(
                [self.start_point[0]],
                [self.start_point[1]],
                c='green',
                s=200,
                marker='o',
                edgecolors='black',
                linewidths=2,
                label='Start',
                zorder=5
            )
            
        # Plot goal point
        if self.goal_point:
            self.scatter_goal = self.ax.scatter(
                [self.goal_point[0]],
                [self.goal_point[1]],
                c='red',
                s=200,
                marker='X',
                edgecolors='black',
                linewidths=2,
                label='Goal',
                zorder=5
            )
            
        if self.start_point or self.goal_point:
            self.ax.legend(loc='upper right')
            
        self.fig.canvas.draw()
        
    def update_status(self) -> None:
        """Update status text."""
        status = []
        if self.start_point:
            status.append(f"Start: ({self.start_point[0]:.1f}, {self.start_point[1]:.1f})")
        else:
            status.append("Start: Not set (Left click)")
            
        if self.goal_point:
            status.append(f"Goal: ({self.goal_point[0]:.1f}, {self.goal_point[1]:.1f})")
        else:
            status.append("Goal: Not set (Right click)")
            
        if self.start_point and self.goal_point:
            dist = ((self.start_point[0] - self.goal_point[0])**2 +
                   (self.start_point[1] - self.goal_point[1])**2)**0.5
            status.append(f"Distance: {dist:.1f}m")
            
        self.status_text.set_text('\n'.join(status))
        
    def clear_points(self, event=None) -> None:
        """Clear selected points."""
        self.start_point = None
        self.goal_point = None
        self.update_plot()
        self.update_status()
        print("[INFO] Points cleared")
        
    def save_points(self, event=None) -> None:
        """Save points to JSON file."""
        if not self.start_point or not self.goal_point:
            print("[ERROR] Both start and goal must be set before saving")
            return
            
        data = {
            'start': {'x': self.start_point[0], 'y': self.start_point[1]},
            'goal': {'x': self.goal_point[0], 'y': self.goal_point[1]},
            'distance_m': ((self.start_point[0] - self.goal_point[0])**2 +
                          (self.start_point[1] - self.goal_point[1])**2)**0.5
        }
        
        with self.output_path.open('w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
            
        print(f"[INFO] Points saved to: {self.output_path.resolve()}")
        
    def print_points(self, event=None) -> None:
        """Print points in command-line format."""
        if self.start_point:
            print(f"\n--start-x {self.start_point[0]:.2f} --start-y {self.start_point[1]:.2f}", end='')
        if self.goal_point:
            print(f" --goal-x {self.goal_point[0]:.2f} --goal-y {self.goal_point[1]:.2f}", end='')
        print("\n")
        
    def quit(self, event=None) -> None:
        """Close the visualization."""
        plt.close()
        
    def set_points_from_args(self, start_x: Optional[float], start_y: Optional[float],
                            goal_x: Optional[float], goal_y: Optional[float]) -> None:
        """Set points from command line arguments."""
        if start_x is not None and start_y is not None:
            self.start_point = (start_x, start_y)
            print(f"[INFO] Start from args: ({start_x}, {start_y})")
            
        if goal_x is not None and goal_y is not None:
            self.goal_point = (goal_x, goal_y)
            print(f"[INFO] Goal from args: ({goal_x}, {goal_y})")
            
    def show(self) -> Tuple[Optional[Tuple[float, float]], Optional[Tuple[float, float]]]:
        """Show the visualization and return selected points."""
        self.setup_plot()
        self.update_plot()
        
        if self.interactive:
            plt.show()
        else:
            plt.show(block=False)
            
        return self.start_point, self.goal_point


def main():
    parser = argparse.ArgumentParser(
        description='Visualize AirSim occupancy grid and select start/goal points'
    )
    parser.add_argument(
        '--grid-path',
        default='astar_stack/maps/generated/city_depthscan_full_z80_res4.npz',
        help='Path to occupancy grid NPZ file'
    )
    parser.add_argument('--start-x', type=float, default=None, help='Start X coordinate')
    parser.add_argument('--start-y', type=float, default=None, help='Start Y coordinate')
    parser.add_argument('--goal-x', type=float, default=None, help='Goal X coordinate')
    parser.add_argument('--goal-y', type=float, default=None, help='Goal Y coordinate')
    parser.add_argument(
        '--interactive',
        action='store_true',
        default=True,
        help='Enable interactive point selection (default: True)'
    )
    parser.add_argument(
        '--no-interactive',
        dest='interactive',
        action='store_false',
        help='Disable interactive mode, just display'
    )
    parser.add_argument(
        '--output',
        default='selected_points.json',
        help='Output file for selected points'
    )
    
    args = parser.parse_args()
    
    # Load grid
    grid_path = Path(args.grid_path)
    if not grid_path.exists():
        print(f"[ERROR] Grid file not found: {grid_path}")
        print(f"[INFO] Current directory: {Path.cwd()}")
        print(f"[INFO] Please run from project root or provide absolute path")
        sys.exit(1)
        
    grid_map = GridMap.load_npz(str(grid_path))
    
    # Create visualizer
    visualizer = MapVisualizer(grid_map, interactive=args.interactive, output_path=Path(args.output))
    
    # Set points from args if provided
    visualizer.set_points_from_args(
        args.start_x, args.start_y,
        args.goal_x, args.goal_y
    )
    
    # Show visualization
    start, goal = visualizer.show()
    
    # Print results
    print("\n" + "="*60)
    print("Selection Results:")
    print("="*60)
    if start:
        print(f"Start: ({start[0]:.2f}, {start[1]:.2f})")
    if goal:
        print(f"Goal:  ({goal[0]:.2f}, {goal[1]:.2f})")
    if start and goal:
        dist = ((start[0] - goal[0])**2 + (start[1] - goal[1])**2)**0.5
        print(f"Distance: {dist:.2f}m")
        print("\nCommand line args:")
        print(f"  --start-x {start[0]:.2f} --start-y {start[1]:.2f} ", end='')
        print(f"--goal-x {goal[0]:.2f} --goal-y {goal[1]:.2f}")
    print("="*60)
    
    # Save to file
    if start and goal:
        data = {
            'start': {'x': start[0], 'y': start[1]},
            'goal': {'x': goal[0], 'y': goal[1]},
            'distance_m': ((start[0] - goal[0])**2 + (start[1] - goal[1])**2)**0.5
        }
        with open(args.output, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        print(f"\n[INFO] Points saved to: {Path(args.output).resolve()}")


if __name__ == "__main__":
    main()
