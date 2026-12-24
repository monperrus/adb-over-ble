package net.monperrus.bleadb;

import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;

/** Copies bytes both ways between two connections until either one ends. No Android dependency. */
final class Relay {
    private static final int BUFFER = 65536;

    private Relay() {}

    static void run(Closeable a, InputStream fromA, OutputStream toA,
            Closeable b, InputStream fromB, OutputStream toB) {
        Thread reverse = new Thread(() -> copy(fromB, toA, a, b), "relay");
        reverse.start();
        copy(fromA, toB, a, b);
        try {
            reverse.join();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    private static void copy(InputStream from, OutputStream to, Closeable a, Closeable b) {
        byte[] buffer = new byte[BUFFER];
        try {
            int count;
            while ((count = from.read(buffer)) > 0) {
                to.write(buffer, 0, count);
                to.flush();
            }
        } catch (IOException e) {
            // Either side hanging up ends the relay like an orderly close.
        } finally {
            close(a); // Unblocks the opposite copy.
            close(b);
        }
    }

    static void close(Closeable closeable) {
        try {
            closeable.close();
        } catch (IOException e) {
            // Nothing left to release.
        }
    }
}
