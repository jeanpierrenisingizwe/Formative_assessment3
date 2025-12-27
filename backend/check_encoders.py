import joblib

# Load the label encoders
label_encoders = joblib.load('label_encoders.pkl')

print("=" * 60)
print("LABEL ENCODER CLASSES")
print("=" * 60)

for col, encoder in label_encoders.items():
    print(f"\n{col}:")
    print(f"  Valid values: {list(encoder.classes_)}")

print("\n" + "=" * 60)