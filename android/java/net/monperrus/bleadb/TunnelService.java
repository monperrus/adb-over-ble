package net.monperrus.bleadb;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.BluetoothSocket;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanFilter;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.IBinder;
import android.os.ParcelUuid;
import android.util.Log;
import java.io.Closeable;
import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.Arrays;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Consumer;

/**
 * Scans for the request that a paired computer advertises, opens an encrypted BLE L2CAP channel to
 * it, and relays the channel to the phone's own adbd on loopback. adbd then authenticates the
 * computer's adb key as usual.
 */
public final class TunnelService extends Service {
    /** Same value as SERVICE_UUID in bleadb/_ble.py. */
    static final UUID SERVICE_UUID = UUID.fromString("b1eadb00-7c1e-4d5a-9f0e-5a6d3c2e1f47");

    private static final String TAG = "bleadb";
    private static final String WAITING = "Waiting for a paired computer";
    private static final int ADBD_PORT = 5555;
    private static final int ADBD_TIMEOUT_MS = 3000;
    private static final String CHANNEL = "tunnel";

    /** L2CAP port (uint16, little endian), then a 4-byte id. */
    private static final int REQUEST_LENGTH = 6;

    private static volatile String lastStatus = "Stopped";
    private static volatile Consumer<String> observer;

    private final Set<Closeable> open = ConcurrentHashMap.newKeySet();
    private BluetoothAdapter adapter;
    private BluetoothLeScanner scanner;
    private volatile byte[] answered = {};

    /** Asks for a short connection interval and 2M PHY; only a GATT client can ask for them. */
    private final BluetoothGattCallback speedUp = new BluetoothGattCallback() {
        @Override
        public void onConnectionStateChange(BluetoothGatt gatt, int status, int state) {
            if (state == BluetoothProfile.STATE_CONNECTED) {
                gatt.requestConnectionPriority(BluetoothGatt.CONNECTION_PRIORITY_HIGH);
                gatt.setPreferredPhy(BluetoothDevice.PHY_LE_2M_MASK, BluetoothDevice.PHY_LE_2M_MASK,
                        BluetoothDevice.PHY_OPTION_NO_PREFERRED);
            }
        }

        @Override
        public void onPhyUpdate(BluetoothGatt gatt, int txPhy, int rxPhy, int status) {
            Log.i(TAG, "PHY tx " + txPhy + " rx " + rxPhy + " status " + status);
        }
    };

    private final ScanCallback requests = new ScanCallback() {
        @Override
        public void onScanResult(int callbackType, ScanResult result) {
            byte[] request = result.getScanRecord() == null ? null
                    : result.getScanRecord().getServiceData(new ParcelUuid(SERVICE_UUID));
            // The computer repeats a request until it has its channel: answer each one once.
            if (request == null || request.length != REQUEST_LENGTH
                    || result.getDevice().getBondState() != BluetoothDevice.BOND_BONDED
                    || Arrays.equals(request, answered)) {
                return;
            }
            answered = request;
            new Thread(() -> answer(result.getDevice(), request), "channel").start();
        }

        @Override
        public void onScanFailed(int error) {
            report("Scanning failed (error " + error + ")");
        }
    };

    private final BroadcastReceiver bluetoothState = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            int state = intent.getIntExtra(BluetoothAdapter.EXTRA_STATE, BluetoothAdapter.ERROR);
            if (state == BluetoothAdapter.STATE_ON) {
                listen();
            } else if (state == BluetoothAdapter.STATE_TURNING_OFF) {
                hangUp();
                report("Bluetooth is off");
            }
        }
    };

    /** Shows the current status to `next`, then each change; null stops it. */
    static void observe(Consumer<String> next) {
        observer = next;
        if (next != null) {
            next.accept(lastStatus);
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel(CHANNEL, "Tunnel", NotificationManager.IMPORTANCE_LOW));
        startForeground(1, notification("Starting"));
        adapter = getSystemService(BluetoothManager.class).getAdapter();
        registerReceiver(bluetoothState, new IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED));
        if (adapter.isEnabled()) {
            listen();
        } else {
            report("Bluetooth is off");
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        unregisterReceiver(bluetoothState);
        hangUp();
        lastStatus = "Stopped";
        observe(observer);
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private Notification notification(String text) {
        PendingIntent show = PendingIntent.getActivity(
                this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
                .setContentTitle(getString(R.string.app_name))
                .setContentText(text)
                .setContentIntent(show)
                .setOngoing(true)
                .build();
    }

    private void report(String text) {
        Log.i(TAG, text);
        lastStatus = text;
        getSystemService(NotificationManager.class).notify(1, notification(text));
        observe(observer);
    }

    private void listen() {
        hangUp();
        scanner = adapter.getBluetoothLeScanner();
        if (scanner == null) {
            report("This phone cannot scan over BLE");
            return;
        }
        // Without a filter, Android stops the scan when the screen is off.
        ScanFilter filter = new ScanFilter.Builder()
                .setServiceData(new ParcelUuid(SERVICE_UUID), new byte[0])
                .build();
        ScanSettings settings = new ScanSettings.Builder()
                .setScanMode(ScanSettings.SCAN_MODE_BALANCED)
                .build();
        scanner.startScan(List.of(filter), settings, requests);
        report(WAITING);
    }

    private void answer(BluetoothDevice computer, byte[] request) {
        int psm = (request[0] & 0xff) | (request[1] & 0xff) << 8;
        BluetoothSocket channel = null;
        try {
            // The non-"insecure" variant refuses a peer that is not paired and encrypted.
            channel = computer.createL2capChannel(psm);
            open.add(channel);
            channel.connect();
        } catch (IOException e) {
            if (channel != null) {
                open.remove(channel);
                Relay.close(channel);
            }
            answered = new byte[0]; // Try again if the computer still asks.
            Log.i(TAG, "Cannot reach the computer: " + e.getMessage());
            return;
        }
        serve(channel);
    }

    private void serve(BluetoothSocket channel) {
        BluetoothDevice peer = channel.getRemoteDevice();
        try (channel; Socket adbd = new Socket()) {
            try {
                adbd.connect(new InetSocketAddress(InetAddress.getByAddress(
                        new byte[] {127, 0, 0, 1}), ADBD_PORT), ADBD_TIMEOUT_MS);
            } catch (IOException e) {
                report("adbd is not on port 5555: run `adb tcpip 5555` over USB");
                return;
            }
            adbd.setTcpNoDelay(true);
            open.add(adbd);
            report("Connected to " + peer.getAddress());
            BluetoothGatt gatt =
                    peer.connectGatt(this, false, speedUp, BluetoothDevice.TRANSPORT_LE);
            Relay.run(channel, channel.getInputStream(), channel.getOutputStream(),
                    adbd, adbd.getInputStream(), adbd.getOutputStream());
            if (gatt != null) {
                gatt.close();
            }
            open.remove(adbd);
            report(WAITING);
        } catch (IOException e) {
            report("Connection lost: " + e.getMessage());
        } finally {
            open.remove(channel);
        }
    }

    private void hangUp() {
        if (scanner != null && adapter.isEnabled()) {
            scanner.stopScan(requests);
        }
        scanner = null;
        open.forEach(Relay::close);
        open.clear();
    }
}
