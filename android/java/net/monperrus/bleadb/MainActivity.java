package net.monperrus.bleadb;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.util.ArrayList;
import java.util.List;

/** Asks for the Bluetooth permissions, starts the tunnel and shows its state. */
public final class MainActivity extends Activity {
    private TextView status;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        status = new TextView(this);
        status.setGravity(Gravity.CENTER);
        Button stop = new Button(this);
        stop.setText("Stop");
        stop.setOnClickListener(view -> stopService(new Intent(this, TunnelService.class)));
        Button start = new Button(this);
        start.setText("Start");
        start.setOnClickListener(view -> startTunnel());
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setGravity(Gravity.CENTER);
        layout.addView(status);
        layout.addView(start);
        layout.addView(stop);
        setContentView(layout);
        startTunnel();
    }

    @Override
    protected void onStart() {
        super.onStart();
        TunnelService.observe(text -> runOnUiThread(() -> status.setText(text)));
    }

    @Override
    protected void onStop() {
        TunnelService.observe(null);
        super.onStop();
    }

    private boolean granted(String permission) {
        return checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    private boolean bluetoothGranted() {
        return granted(Manifest.permission.BLUETOOTH_SCAN)
                && granted(Manifest.permission.BLUETOOTH_CONNECT);
    }

    private void startTunnel() {
        if (bluetoothGranted()) {
            startForegroundService(new Intent(this, TunnelService.class));
            return;
        }
        List<String> wanted = new ArrayList<>();
        wanted.add(Manifest.permission.BLUETOOTH_SCAN);
        wanted.add(Manifest.permission.BLUETOOTH_CONNECT);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            wanted.add(Manifest.permission.POST_NOTIFICATIONS);
        }
        requestPermissions(wanted.toArray(new String[0]), 0);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        if (bluetoothGranted()) {
            startTunnel();
        } else {
            status.setText("The Nearby devices permission is needed");
        }
    }
}
