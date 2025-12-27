from flask import Flask, request, jsonify
from flask_cors import CORS
import pandas as pd
import numpy as np
import joblib
from datetime import datetime
import os

# Import database models
from database import SessionLocal, Prediction, init_db, test_connection

# ======================================
# INITIALIZE FLASK
# ======================================
app = Flask(__name__)
CORS(app)

# ======================================
# INITIALIZE DATABASE
# ======================================
print("\n🔌 Testing database connection...")
if test_connection():
    print("✅ Database connected successfully")
    init_db()
else:
    print("⚠️ Warning: Database connection failed. Will use CSV fallback.")

# ======================================
# LOAD ARTIFACTS
# ======================================
try:
    model = joblib.load('model.pkl')
    scaler = joblib.load('scaler.pkl')
    label_encoders = joblib.load('label_encoders.pkl')
    feature_columns = joblib.load('feature_columns.pkl')
    print("✅ Model and artifacts loaded successfully")
    
    print("\n📋 Expected values for categorical features:")
    for col, encoder in label_encoders.items():
        print(f"  {col}: {list(encoder.classes_)}")
    print()
except Exception as e:
    print(f"❌ Error loading artifacts: {e}")
    exit(1)

# ======================================
# PREDICTION LOG FILE (CSV FALLBACK)
# ======================================
LOG_FILE = "predictions_log.csv"

if not os.path.exists(LOG_FILE):
    log_df = pd.DataFrame(columns=[
        "timestamp", "name", "annual_income", "loan_amount", "debt_to_income_ratio",
        "credit_score", "interest_rate", "gender", "marital_status", "education_level",
        "employment_status", "loan_purpose", "grade_subgrade", "prediction", "probability"
    ])
    log_df.to_csv(LOG_FILE, index=False)
    print("✅ Created predictions log file")

# ======================================
# UTILITY FUNCTIONS
# ======================================
def preprocess_input(data: dict) -> pd.DataFrame:
    """
    Preprocess single or batch input to match training structure
    """
    df = pd.DataFrame(data)

    # Encode categorical features with error handling
    for col, encoder in label_encoders.items():
        if col in df.columns:
            try:
                df[col] = encoder.transform(df[col].astype(str))
            except ValueError as e:
                invalid_values = set(df[col].astype(str)) - set(encoder.classes_)
                raise ValueError(
                    f"Invalid values for '{col}': {invalid_values}. "
                    f"Expected one of: {list(encoder.classes_)}"
                )

    # Ensure correct column order
    df = df[feature_columns]

    # Scale features
    df_scaled = scaler.transform(df)

    return df_scaled


def log_to_database(original_df, predictions, probabilities):
    """Log predictions to MySQL database"""
    try:
        db = SessionLocal()
        
        for idx, row in original_df.iterrows():
            prediction_record = Prediction(
                name=row.get('name', 'Unknown'),
                annual_income=float(row['annual_income']),
                debt_to_income_ratio=float(row['debt_to_income_ratio']),
                credit_score=float(row['credit_score']),
                loan_amount=float(row['loan_amount']),
                interest_rate=float(row['interest_rate']),
                gender=str(row['gender']),
                marital_status=str(row['marital_status']),
                education_level=str(row['education_level']),
                employment_status=str(row['employment_status']),
                loan_purpose=str(row['loan_purpose']),
                grade_subgrade=str(row['grade_subgrade']),
                prediction=int(predictions[idx]),
                probability=float(probabilities[idx]),
                created_at=datetime.utcnow()
            )
            db.add(prediction_record)
        
        db.commit()
        print(f"✅ Saved {len(predictions)} prediction(s) to database")
        return True
    except Exception as e:
        print(f"⚠️ Error saving to database: {e}")
        db.rollback()
        return False
    finally:
        db.close()


def log_to_csv(original_df, predictions, probabilities):
    """Log predictions to CSV file (fallback)"""
    try:
        log_df = original_df.copy()
        log_df["prediction"] = predictions
        log_df["probability"] = probabilities
        log_df["timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        # Reorder columns
        cols = ["timestamp", "name", "annual_income", "loan_amount", "debt_to_income_ratio",
                "credit_score", "interest_rate", "gender", "marital_status", "education_level",
                "employment_status", "loan_purpose", "grade_subgrade", "prediction", "probability"]
        log_df = log_df[[col for col in cols if col in log_df.columns]]
        
        log_df.to_csv(LOG_FILE, mode="a", header=False, index=False)
        print(f"✅ Logged {len(predictions)} prediction(s) to CSV")
        return True
    except Exception as e:
        print(f"⚠️ Warning: Could not log to CSV: {e}")
        return False


def log_predictions(original_df, predictions, probabilities):
    """Log predictions to both database and CSV"""
    # Try database first
    db_success = log_to_database(original_df, predictions, probabilities)
    
    # Also log to CSV as backup
    csv_success = log_to_csv(original_df, predictions, probabilities)
    
    if not db_success and not csv_success:
        print("⚠️ Warning: Failed to log predictions to both database and CSV")


# ======================================
# ROUTES
# ======================================

@app.route("/")
def home():
    """Health check endpoint"""
    return jsonify({
        "message": "Loan Payback Prediction API is running",
        "version": "1.0",
        "database": "Connected" if test_connection() else "Disconnected",
        "endpoints": [
            "/",
            "/get-valid-values",
            "/predict",
            "/predict-batch",
            "/logs"
        ]
    })


@app.route("/get-valid-values", methods=["GET"])
def get_valid_values():
    """Return valid values for all categorical fields"""
    try:
        valid_values = {}
        for col, encoder in label_encoders.items():
            valid_values[col] = list(encoder.classes_)
        return jsonify(valid_values)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/predict", methods=["POST"])
def predict_single():
    """Single prediction endpoint"""
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({"error": "No data provided"}), 400

        input_df = pd.DataFrame([data])

        # Preprocess
        X_scaled = preprocess_input(input_df)

        # Predict
        prediction = int(model.predict(X_scaled)[0])
        probability = float(model.predict_proba(X_scaled)[0][1])

        # Log to database and CSV
        log_predictions(input_df, [prediction], [probability])

        return jsonify({
            "prediction": prediction,
            "probability": probability
        })
        
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        print(f"Error in predict_single: {e}")
        return jsonify({"error": f"An error occurred: {str(e)}"}), 500


@app.route("/predict-batch", methods=["POST"])
def predict_batch():
    """Batch prediction endpoint"""
    try:
        if "file" not in request.files:
            return jsonify({"error": "CSV file not provided"}), 400

        file = request.files["file"]
        
        if file.filename == '':
            return jsonify({"error": "No file selected"}), 400
            
        if not file.filename.endswith('.csv'):
            return jsonify({"error": "File must be a CSV"}), 400

        df = pd.read_csv(file)
        
        if df.empty:
            return jsonify({"error": "CSV file is empty"}), 400

        # Keep original for logging
        original_df = df.copy()

        # Preprocess
        X_scaled = preprocess_input(df)

        # Predict
        predictions = model.predict(X_scaled)
        probabilities = model.predict_proba(X_scaled)[:, 1]

        # Log to database and CSV
        log_predictions(original_df, predictions, probabilities)

        results = [
            {
                "prediction": int(pred),
                "probability": float(prob)
            }
            for pred, prob in zip(predictions, probabilities)
        ]

        return jsonify({"results": results})
        
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        print(f"Error in predict_batch: {e}")
        return jsonify({"error": f"An error occurred: {str(e)}"}), 500


@app.route("/logs", methods=["GET"])
def view_logs():
    """View all logged predictions from database"""
    try:
        # Try to get from database first
        db = SessionLocal()
        predictions = db.query(Prediction).order_by(Prediction.created_at.desc()).limit(50).all()
        
        if predictions:
            results = []
            for pred in predictions:
                results.append({
                    "timestamp": pred.created_at.strftime("%Y-%m-%d %H:%M:%S") if pred.created_at else "N/A",
                    "name": pred.name or "N/A",
                    "annual_income": pred.annual_income,
                    "loan_amount": pred.loan_amount,
                    "credit_score": pred.credit_score,
                    "prediction": pred.prediction,
                    "probability": pred.probability
                })
            db.close()
            return jsonify(results)
        else:
            # Fallback to CSV if database is empty
            db.close()
            if os.path.exists(LOG_FILE):
                df = pd.read_csv(LOG_FILE)
                if not df.empty:
                    return jsonify(df.to_dict(orient="records"))
            return jsonify([])
            
    except Exception as e:
        print(f"Error loading logs: {e}")
        # Fallback to CSV
        try:
            if os.path.exists(LOG_FILE):
                df = pd.read_csv(LOG_FILE)
                return jsonify(df.to_dict(orient="records"))
            return jsonify([])
        except:
            return jsonify({"error": str(e)}), 500


# ======================================
# RUN SERVER
# ======================================
if __name__ == "__main__":
    print("\n" + "="*60)
    print("🚀 Starting Loan Prediction API Server")
    print("="*60)
    print("📍 Server will run on: http://127.0.0.1:5000")
    print("📖 API Documentation: http://127.0.0.1:5000")
    print("="*60 + "\n")
    
    app.run(debug=True, host='0.0.0.0', port=5000)