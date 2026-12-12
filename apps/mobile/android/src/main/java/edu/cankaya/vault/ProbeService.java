package edu.cankaya.vault;

import android.os.CancellationSignal;
import android.service.autofill.*;
import android.util.Log;

public final class ProbeService extends AutofillService {
    @Override public void onFillRequest(FillRequest request, CancellationSignal signal,
                                        FillCallback callback) {
        if (signal.isCanceled()) return;
        Log.i("VaultProbe", "Autofill service invoked");
        callback.onSuccess(null);
    }

    @Override public void onSaveRequest(SaveRequest request, SaveCallback callback) {
        callback.onFailure("Saving is disabled in diagnostics");
    }
}
