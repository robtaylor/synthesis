// division is only supported
module bad_divide_signed (input logic signed [7:0] a, output logic signed [7:0] q);
    assign q = a / 4;
endmodule
