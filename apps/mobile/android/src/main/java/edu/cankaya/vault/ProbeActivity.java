package edu.cankaya.vault;

import android.app.Activity;
import android.hardware.biometrics.BiometricPrompt;
import android.net.Uri;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.provider.Settings;
import android.content.Intent;
import android.widget.*;
import java.net.URI;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

public final class ProbeActivity extends Activity {
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private CancellationSignal signal;
    private LinearLayout panel;

    private TextView label(String text) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextSize(17);
        panel.addView(label);
        return label;
    }

    private Button button(String title) {
        Button button = new Button(this);
        button.setText(title);
        panel.addView(button);
        return button;
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        ScrollView scroll = new ScrollView(this);
        panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        panel.setPadding(pad, pad * 2, pad, pad * 2);
        scroll.addView(panel);
        setContentView(scroll);
        label("Vault diagnostics").setTextSize(28);
        EditText origin = new EditText(this);
        origin.setHint("https://server.example");
        origin.setSingleLine();
        panel.addView(origin);
        Button check = button("Check connection");
        TextView network = label("Not checked");
        check.setOnClickListener(v -> {
            String input = origin.getText().toString();
            check.setEnabled(false);
            network.setText("Checking…");
            worker.execute(() -> {
                boolean ready = probe(input);
                runOnUiThread(() -> {
                    if (isDestroyed()) return;
                    check.setEnabled(true);
                    network.setText(ready ? "Backend and database ready at " + input
                                          : "Cannot verify backend. Check HTTPS origin.");
                });
            });
        });
        Button test = button("Test biometrics");
        TextView result = label("Not checked");
        test.setOnClickListener(v -> {
            signal = new CancellationSignal();
            result.setText("Waiting for confirmation…");
            new BiometricPrompt.Builder(this).setTitle("Test vault confirmation")
                .setNegativeButton("Cancel", getMainExecutor(), (dialog, which) ->
                    result.setText("Cancelled"))
                .build().authenticate(signal, getMainExecutor(),
                    new BiometricPrompt.AuthenticationCallback() {
                        @Override public void onAuthenticationSucceeded(
                            BiometricPrompt.AuthenticationResult response) {
                            result.setText("Biometrics confirmed");
                        }
                        @Override public void onAuthenticationError(int code, CharSequence message) {
                            result.setText(message);
                        }
                    });
        });
        button("Enable test autofill").setOnClickListener(v -> {
            try {
                startActivity(new Intent(Settings.ACTION_REQUEST_SET_AUTOFILL_SERVICE,
                    Uri.parse("package:" + getPackageName())));
            } catch (android.content.ActivityNotFoundException e) {
                label("Choose Vault diagnostics in system autofill settings.");
            }
        });
        label("This diagnostic service returns no passwords. Restore your previous provider after testing.");
    }

    private static boolean probe(String input) {
        HttpsURLConnection connection = null;
        try {
            URI endpoint = Endpoint.health(input);
            connection = (HttpsURLConnection) endpoint.toURL().openConnection();
            connection.setInstanceFollowRedirects(false);
            connection.setUseCaches(false);
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(5000);
            if (connection.getResponseCode() != 200) return false;
            try (java.io.InputStream in = connection.getInputStream()) {
                byte[] bytes = new byte[4096];
                int n = 0;
                while (n < bytes.length) {
                    int count = in.read(bytes, n, bytes.length - n);
                    if (count == -1) break;
                    n += count;
                }
                if (n == bytes.length) return false;
                JSONObject data = new JSONObject(new String(bytes, 0, n, "UTF-8"));
                return "ok".equals(data.optString("status")) && "ok".equals(data.optString("database"));
            }
        } catch (Exception e) {
            return false;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    @Override protected void onDestroy() {
        if (signal != null) signal.cancel();
        worker.shutdownNow();
        super.onDestroy();
    }
}
